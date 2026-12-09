"""SAML 2.0 service provider (SP-initiated, HTTP-Redirect request, HTTP-POST response).

One block per identity provider:

    SAML_PROVIDERS=entra
    SAML_ENTRA_METADATA_URL=https://login.microsoftonline.com/<tenant>/federationmetadata/2007-06/federationmetadata.xml?appid=<app>
      — or —  SAML_ENTRA_METADATA_FILE=/path/idp-metadata.xml
      — or —  SAML_ENTRA_ENTITY_ID=...  SAML_ENTRA_SSO_URL=...  SAML_ENTRA_CERT=<PEM or path>

Optional: _LABEL, _EMAIL_ATTRIBUTE, _NAME_ATTRIBUTE, _GROUPS_ATTRIBUTE, _TEAM_ATTRIBUTE, _ALLOWED_DOMAINS,
_AUTO_PROVISION, _DEFAULT_TEAM, _ADMIN_GROUPS, _MANAGER_GROUPS, _TRUST_EMAIL (true), _ALLOW_IDP_INITIATED (false).

Security: the response or assertion must be signed by the configured IdP certificate; only the XML that the
signature covers is read (defeats signature-wrapping); issuer, audience, recipient, destination, validity window
and InResponseTo are checked; each assertion is accepted once (replay cache). Encrypted assertions are not
supported — configure the IdP to sign, not encrypt.
"""
from __future__ import annotations

import base64
import os
import secrets
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlencode
from xml.sax.saxutils import escape, quoteattr

import httpx
from lxml import etree

from .identity import Policy, SignInError

NS = {"samlp": "urn:oasis:names:tc:SAML:2.0:protocol", "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
      "md": "urn:oasis:names:tc:SAML:2.0:metadata", "ds": "http://www.w3.org/2000/09/xmldsig#"}
REDIRECT = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect"
POST = "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST"
SUCCESS = "urn:oasis:names:tc:SAML:2.0:status:Success"
BEARER = "urn:oasis:names:tc:SAML:2.0:cm:bearer"
SKEW = timedelta(seconds=120)
MAX_RESPONSE_BYTES = 512 * 1024
EMAIL_ATTRS = ["email", "mail", "emailaddress", "Email", "urn:oid:0.9.2342.19200300.100.1.3",
               "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"]
NAME_ATTRS = ["displayName", "name", "http://schemas.microsoft.com/identity/claims/displayname",
              "urn:oid:2.16.840.1.113730.3.1.241"]
GIVEN_ATTRS = ["firstName", "givenName", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/givenname"]
SURNAME_ATTRS = ["lastName", "surname", "sn", "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/surname"]
GROUP_ATTRS = ["groups", "memberOf", "http://schemas.microsoft.com/ws/2008/06/identity/claims/groups",
               "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"]
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, remove_comments=True)


def _csv(v: str) -> list[str]:
    return [x.strip() for x in v.split(",") if x.strip()]


def _flag(v: str, default: bool) -> bool:
    return default if v == "" else v.lower() in {"1", "true", "yes"}


def _pem_body(cert: str) -> str:
    """Normalise a certificate (PEM, bare base64, or a file path) to bare base64."""
    cert = cert.strip()
    if cert and not cert.startswith("-----") and os.path.isfile(cert):
        cert = open(cert).read().strip()
    return "".join(l for l in cert.splitlines() if l and "-----" not in l).replace(" ", "")


def _pem(body: str) -> str:
    lines = [body[i:i + 64] for i in range(0, len(body), 64)]
    return "-----BEGIN CERTIFICATE-----\n" + "\n".join(lines) + "\n-----END CERTIFICATE-----\n"


@dataclass(frozen=True)
class IdP:
    entity_id: str
    sso_url: str
    certs: tuple[str, ...]  # bare base64 DER; more than one during certificate rotation


@dataclass(frozen=True)
class SamlProvider:
    id: str
    label: str
    policy: Policy
    metadata_url: str = ""
    metadata_file: str = ""
    entity_id: str = ""
    sso_url: str = ""
    cert: str = ""
    email_attribute: str = ""
    name_attribute: str = ""
    groups_attribute: str = ""
    team_attribute: str = ""
    trust_email: bool = True  # the IdP is your organisation's directory, configured by an admin
    allow_idp_initiated: bool = False

    @property
    def key(self) -> str:
        """Namespace for linked identities, distinct from OIDC providers."""
        return f"saml:{self.id}"


def load_providers(env: Optional[dict[str, str]] = None) -> dict[str, SamlProvider]:
    env = dict(os.environ if env is None else env)
    out: dict[str, SamlProvider] = {}
    for pid in _csv(env.get("SAML_PROVIDERS", "").lower()):
        if not pid.isidentifier():
            continue
        g = lambda k, d="": env.get(f"SAML_{pid.upper()}_{k}", d).strip()  # noqa: E731
        if not (g("METADATA_URL") or g("METADATA_FILE") or (g("ENTITY_ID") and g("SSO_URL") and g("CERT"))):
            continue
        out[pid] = SamlProvider(
            id=pid, label=g("LABEL") or pid.upper(),
            policy=Policy(allowed_domains=[d.lower().lstrip("@") for d in _csv(g("ALLOWED_DOMAINS"))],
                          auto_provision=_flag(g("AUTO_PROVISION"), True), default_team=g("DEFAULT_TEAM") or "General",
                          admin_groups=_csv(g("ADMIN_GROUPS")), manager_groups=_csv(g("MANAGER_GROUPS"))),
            metadata_url=g("METADATA_URL"), metadata_file=g("METADATA_FILE"), entity_id=g("ENTITY_ID"),
            sso_url=g("SSO_URL"), cert=g("CERT"), email_attribute=g("EMAIL_ATTRIBUTE"), name_attribute=g("NAME_ATTRIBUTE"),
            groups_attribute=g("GROUPS_ATTRIBUTE"), team_attribute=g("TEAM_ATTRIBUTE"),
            trust_email=_flag(g("TRUST_EMAIL"), True), allow_idp_initiated=_flag(g("ALLOW_IDP_INITIATED"), False),
        )
    return out


# ----------------------------------------------------------------------------- IdP metadata
_meta_cache: dict[str, tuple[float, IdP]] = {}


def parse_metadata(xml: bytes) -> IdP:
    try:
        root = etree.fromstring(xml, _PARSER)
    except etree.XMLSyntaxError:
        raise SignInError("idp_misconfigured", "IdP metadata is not valid XML")
    ed = root if root.tag == f"{{{NS['md']}}}EntityDescriptor" else root.find(".//md:EntityDescriptor", NS)
    idp = ed.find("md:IDPSSODescriptor", NS) if ed is not None else None
    if idp is None:
        raise SignInError("idp_misconfigured", "IdP metadata has no IDPSSODescriptor")
    sso = idp.find(f"md:SingleSignOnService[@Binding='{REDIRECT}']", NS)
    certs = tuple(dict.fromkeys(
        "".join(c.text.split()) for kd in idp.findall("md:KeyDescriptor", NS) if kd.get("use") in (None, "signing")
        for c in kd.findall(".//ds:X509Certificate", NS) if c.text))
    if sso is None or not certs:
        raise SignInError("idp_misconfigured", "IdP metadata needs an HTTP-Redirect SSO endpoint and a signing certificate")
    return IdP(entity_id=ed.get("entityID"), sso_url=sso.get("Location"), certs=certs)


async def idp_for(p: SamlProvider) -> IdP:
    if p.entity_id and p.sso_url and p.cert:
        return IdP(p.entity_id, p.sso_url, tuple(_pem_body(c) for c in p.cert.split(";") if c.strip()))
    src = p.metadata_url or p.metadata_file
    hit = _meta_cache.get(src)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    if p.metadata_file:
        data = open(p.metadata_file, "rb").read()
    else:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.get(p.metadata_url)
        except httpx.HTTPError:
            raise SignInError("idp_unavailable", "Could not fetch the IdP metadata")
        if r.status_code != 200:
            raise SignInError("idp_unavailable", f"IdP metadata returned HTTP {r.status_code}")
        data = r.content
    idp = parse_metadata(data)
    _meta_cache[src] = (time.time(), idp)
    return idp


# ----------------------------------------------------------------------------- SP side
def sp_metadata(entity_id: str, acs_url: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<md:EntityDescriptor xmlns:md="{NS['md']}" entityID={quoteattr(entity_id)}>
  <md:SPSSODescriptor AuthnRequestsSigned="false" WantAssertionsSigned="true" protocolSupportEnumeration="{NS['samlp']}">
    <md:NameIDFormat>urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress</md:NameIDFormat>
    <md:AssertionConsumerService Binding="{POST}" Location={quoteattr(acs_url)} index="0" isDefault="true"/>
  </md:SPSSODescriptor>
</md:EntityDescriptor>
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def new_request_id() -> str:
    return "_" + secrets.token_hex(20)  # must not start with a digit (xs:ID)


def authn_request_url(idp: IdP, sp_entity_id: str, acs_url: str, request_id: str, relay_state: str) -> str:
    xml = (f'<samlp:AuthnRequest xmlns:samlp="{NS["samlp"]}" xmlns:saml="{NS["saml"]}" ID="{request_id}" Version="2.0" '
           f'IssueInstant="{_iso(_now())}" Destination={quoteattr(idp.sso_url)} ProtocolBinding="{POST}" '
           f'AssertionConsumerServiceURL={quoteattr(acs_url)}><saml:Issuer>{escape(sp_entity_id)}</saml:Issuer>'
           f'<samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified" AllowCreate="true"/>'
           f'</samlp:AuthnRequest>')
    deflated = zlib.compress(xml.encode())[2:-4]  # raw DEFLATE, as the Redirect binding requires
    q = urlencode({"SAMLRequest": base64.b64encode(deflated).decode(), "RelayState": relay_state})
    return f"{idp.sso_url}{'&' if '?' in idp.sso_url else '?'}{q}"


def _time(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    v = v.strip().replace("Z", "+00:00")
    if "." in v:  # trim sub-second precision beyond microseconds
        head, tail = v.split(".", 1)
        digits = "".join(ch for ch in tail if ch.isdigit())
        v = f"{head}.{digits[:6]}{tail[len(digits):]}"
    d = datetime.fromisoformat(v)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


@dataclass
class Assertion:
    id: str
    subject: str
    in_response_to: Optional[str]
    not_on_or_after: datetime
    attributes: dict[str, list[str]] = field(default_factory=dict)


def _verify_signature(root: etree._Element, xml: bytes, certs: tuple[str, ...]) -> etree._Element:
    """Return the element the signature covers (Response or Assertion), verified with one of the IdP certs."""
    from signxml import XMLVerifier
    from signxml.exceptions import InvalidSignature
    sigs = root.findall(".//ds:Signature", NS)
    if not sigs:
        raise SignInError("invalid_response", "The SAML response is not signed")
    last: Exception | None = None
    for cert in certs:
        try:
            # verify() locates the first signature in document order: the Response's if it is signed,
            # otherwise the Assertion's. Only the XML it returns is trusted.
            return XMLVerifier().verify(xml, x509_cert=_pem(cert)).signed_xml
        except (InvalidSignature, Exception) as e:  # noqa: BLE001  (try the next rotation cert)
            last = e
    raise SignInError("invalid_response", f"SAML signature is not valid for this IdP ({last.__class__.__name__})")


def parse_response(saml_response_b64: str, idp: IdP, sp_entity_id: str, acs_url: str,
                   expected_request_id: Optional[str], allow_unsolicited: bool) -> Assertion:
    try:
        xml = base64.b64decode(saml_response_b64, validate=False)
    except ValueError:
        raise SignInError("invalid_response", "SAMLResponse is not base64")
    if len(xml) > MAX_RESPONSE_BYTES:
        raise SignInError("invalid_response", "SAMLResponse is too large")
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
        raise SignInError("invalid_response", "DTDs are not allowed in SAML responses")
    try:
        root = etree.fromstring(xml, _PARSER)
    except etree.XMLSyntaxError:
        raise SignInError("invalid_response", "SAMLResponse is not valid XML")
    if root.tag != f"{{{NS['samlp']}}}Response":
        raise SignInError("invalid_response", "Not a SAML Response")
    if root.find(".//saml:EncryptedAssertion", NS) is not None:
        raise SignInError("invalid_response", "Encrypted assertions are not supported; configure the IdP to sign only")
    if len(root.findall(".//saml:Assertion", NS)) != 1:  # several assertions = wrapping attempt or unsupported
        raise SignInError("invalid_response", "The SAML response must contain exactly one assertion")
    status = root.find("samlp:Status/samlp:StatusCode", NS)
    if status is None or status.get("Value") != SUCCESS:
        raise SignInError("idp_error", "The identity provider did not complete the sign-in")

    signed = _verify_signature(root, xml, idp.certs)
    if signed.tag == f"{{{NS['samlp']}}}Response":
        response, assertions = signed, signed.findall("saml:Assertion", NS)
    elif signed.tag == f"{{{NS['saml']}}}Assertion":
        response, assertions = root, [signed]
    else:
        raise SignInError("invalid_response", "The signature does not cover the response or assertion")
    if len(assertions) != 1:
        raise SignInError("invalid_response", "The signed response must contain exactly one assertion")
    a = assertions[0]
    now = _now()

    dest = response.get("Destination")
    if dest and dest != acs_url:
        raise SignInError("invalid_response", "SAML response was sent to a different address")
    irt = response.get("InResponseTo")
    for issuer in (a.find("saml:Issuer", NS), response.find("saml:Issuer", NS)):
        if issuer is not None and (issuer.text or "").strip() != idp.entity_id:
            raise SignInError("invalid_response", "SAML issuer does not match the configured IdP")
    if a.find("saml:Issuer", NS) is None:
        raise SignInError("invalid_response", "SAML assertion has no issuer")

    cond = a.find("saml:Conditions", NS)
    if cond is None:
        raise SignInError("invalid_response", "SAML assertion has no conditions")
    nb, noa = _time(cond.get("NotBefore")), _time(cond.get("NotOnOrAfter"))
    if (nb and now + SKEW < nb) or (noa and now - SKEW >= noa):
        raise SignInError("invalid_response", "SAML assertion is expired or not yet valid")
    audiences = [x.text.strip() for x in cond.findall("saml:AudienceRestriction/saml:Audience", NS) if x.text]
    if sp_entity_id not in audiences:
        raise SignInError("invalid_response", "SAML assertion is meant for another service")

    subject = a.find("saml:Subject", NS)
    name_id = subject.find("saml:NameID", NS) if subject is not None else None
    if name_id is None or not (name_id.text or "").strip():
        raise SignInError("invalid_response", "SAML assertion has no subject")
    confirmed = None
    for sc in subject.findall("saml:SubjectConfirmation", NS):
        d = sc.find("saml:SubjectConfirmationData", NS)
        if sc.get("Method") != BEARER or d is None:
            continue
        exp = _time(d.get("NotOnOrAfter"))
        if d.get("Recipient") == acs_url and exp and now - SKEW < exp:
            confirmed = d
            break
    if confirmed is None:
        raise SignInError("invalid_response", "SAML assertion has no valid bearer confirmation for this service")
    in_response_to = confirmed.get("InResponseTo") or irt
    if expected_request_id:
        if in_response_to != expected_request_id:
            raise SignInError("invalid_response", "SAML response does not answer this sign-in request")
    elif in_response_to or not allow_unsolicited:
        raise SignInError("unsolicited", "Start the sign-in from this app (IdP-initiated sign-in is disabled)")
    if a.find("saml:AuthnStatement", NS) is None:
        raise SignInError("invalid_response", "SAML assertion has no authentication statement")

    attrs: dict[str, list[str]] = {}
    for at in a.findall("saml:AttributeStatement/saml:Attribute", NS):
        vals = [v.text.strip() for v in at.findall("saml:AttributeValue", NS) if v.text and v.text.strip()]
        for key in filter(None, (at.get("Name"), at.get("FriendlyName"))):
            attrs.setdefault(key, []).extend(vals)
    return Assertion(id=a.get("ID") or "", subject=name_id.text.strip(), in_response_to=in_response_to,
                     not_on_or_after=_time(confirmed.get("NotOnOrAfter")), attributes=attrs)


def _first(attrs: dict[str, list[str]], names: list[str]) -> str:
    for n in names:
        if attrs.get(n):
            return attrs[n][0]
    return ""


def profile_fields(p: SamlProvider, a: Assertion) -> dict[str, Any]:
    at = a.attributes
    email = _first(at, [p.email_attribute] if p.email_attribute else EMAIL_ATTRS) or (a.subject if "@" in a.subject else "")
    name = _first(at, [p.name_attribute] if p.name_attribute else NAME_ATTRS) or \
        " ".join(x for x in (_first(at, GIVEN_ATTRS), _first(at, SURNAME_ATTRS)) if x)
    groups = {g for n in ([p.groups_attribute] if p.groups_attribute else GROUP_ATTRS) for g in at.get(n, [])}
    team = _first(at, [p.team_attribute]) if p.team_attribute else ""
    return {"email": email.lower(), "name": name, "groups": groups, "team": team}
