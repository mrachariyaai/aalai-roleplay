"""SAML 2.0 SP: real XML signatures, and the classic attacks (wrapping, tampering, replay, wrong audience...)."""
import base64
import copy
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from lxml import etree
from signxml import XMLSigner

from app.main import app
from app.services import saml

IDP = "https://idp.corp.test"
SP_BASE = "http://testserver/api/v1/auth/saml/corp"


def make_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "idp.corp.test")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=365)).sign(key, hashes.SHA256()))
    return (key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()),
            cert.public_bytes(serialization.Encoding.PEM))


KEY, CERT = make_cert()
OTHER_KEY, OTHER_CERT = make_cert()


def iso(d):
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def response_xml(rid, email="anita@corp.test", subject="00u-anita", groups=("Sales Managers",), audience=f"{SP_BASE}/metadata",
                 recipient=f"{SP_BASE}/acs", minutes=5, aid="_a1", irt=None):
    now = datetime.now(timezone.utc)
    irt = rid if irt is None else irt
    irt_attr = f' InResponseTo="{irt}"' if irt else ""
    group_vals = "".join(f"<saml:AttributeValue>{g}</saml:AttributeValue>" for g in groups)
    return f"""<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol" xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"
 ID="_r1" Version="2.0" IssueInstant="{iso(now)}" Destination="{SP_BASE}/acs"{irt_attr}>
 <saml:Issuer>{IDP}</saml:Issuer>
 <samlp:Status><samlp:StatusCode Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>
 <saml:Assertion ID="{aid}" Version="2.0" IssueInstant="{iso(now)}">
  <saml:Issuer>{IDP}</saml:Issuer>
  <saml:Subject><saml:NameID Format="urn:oasis:names:tc:SAML:1.1:nameid-format:unspecified">{subject}</saml:NameID>
   <saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">
    <saml:SubjectConfirmationData{irt_attr} NotOnOrAfter="{iso(now + timedelta(minutes=minutes))}" Recipient="{recipient}"/>
   </saml:SubjectConfirmation></saml:Subject>
  <saml:Conditions NotBefore="{iso(now - timedelta(minutes=1))}" NotOnOrAfter="{iso(now + timedelta(minutes=minutes))}">
   <saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction></saml:Conditions>
  <saml:AuthnStatement AuthnInstant="{iso(now)}"><saml:AuthnContext><saml:AuthnContextClassRef>urn:oasis:names:tc:SAML:2.0:ac:classes:Password</saml:AuthnContextClassRef></saml:AuthnContext></saml:AuthnStatement>
  <saml:AttributeStatement>
   <saml:Attribute Name="email"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute>
   <saml:Attribute Name="firstName"><saml:AttributeValue>Anita</saml:AttributeValue></saml:Attribute>
   <saml:Attribute Name="lastName"><saml:AttributeValue>Desai</saml:AttributeValue></saml:Attribute>
   <saml:Attribute Name="department"><saml:AttributeValue>Enterprise Sales</saml:AttributeValue></saml:Attribute>
   <saml:Attribute Name="groups">{group_vals}</saml:Attribute>
  </saml:AttributeStatement>
 </saml:Assertion>
</samlp:Response>"""


def sign(xml, what="assertion", key=KEY, cert=CERT):
    root = etree.fromstring(xml.encode())
    signer = XMLSigner(signature_algorithm="rsa-sha256", digest_algorithm="sha256",
                       c14n_algorithm="http://www.w3.org/2001/10/xml-exc-c14n#")
    if what == "response":
        return etree.tostring(signer.sign(root, key=key, cert=cert, reference_uri=root.get("ID")))
    a = root.find("{urn:oasis:names:tc:SAML:2.0:assertion}Assertion")
    signed = signer.sign(copy.deepcopy(a), key=key, cert=cert, reference_uri=a.get("ID"))
    root.replace(a, signed)
    return etree.tostring(root)


@pytest.fixture
def corp(monkeypatch):
    for k, v in {"SAML_PROVIDERS": "corp", "SAML_CORP_LABEL": "Corp SAML", "SAML_CORP_ENTITY_ID": IDP,
                 "SAML_CORP_SSO_URL": f"{IDP}/sso", "SAML_CORP_CERT": CERT.decode(), "SAML_CORP_TEAM_ATTRIBUTE": "department",
                 "SAML_CORP_MANAGER_GROUPS": "Sales Managers", "SAML_CORP_ADMIN_GROUPS": "IT Admins"}.items():
        monkeypatch.setenv(k, v)


def start(c, next_path="/assignments"):
    r = c.get("/api/v1/auth/saml/corp/start", params={"next": next_path}, follow_redirects=False)
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    req = zlib.decompress(base64.b64decode(q["SAMLRequest"][0]), -15).decode()
    rid = etree.fromstring(req.encode()).get("ID")
    assert q["RelayState"] == [rid] and f'AssertionConsumerServiceURL="{SP_BASE}/acs"' in req
    return rid


def post(c, xml_bytes, relay):
    r = c.post("/api/v1/auth/saml/corp/acs", data={"SAMLResponse": base64.b64encode(xml_bytes).decode(),
                                                   **({"RelayState": relay} if relay else {})}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r.headers["location"]


def err(loc):
    return parse_qs(urlparse(loc).query).get("sso_error", [None])[0]


def test_metadata_and_provider_listing(corp):
    with TestClient(app) as c:
        md = c.get("/api/v1/auth/saml/corp/metadata").text
        assert f'entityID="{SP_BASE}/metadata"' in md and f'Location="{SP_BASE}/acs"' in md
        provs = c.get("/api/v1/auth/sso/providers").json()["data"]["providers"]
        assert {"id": "saml-corp", "label": "Corp SAML", "type": "saml", "start_url": "/api/v1/auth/saml/corp/start"} in provs


@pytest.mark.parametrize("what", ["assertion", "response"])
def test_sign_in_provisions_user(corp, what):
    with TestClient(app) as c:
        rid = start(c)
        loc = post(c, sign(response_xml(rid, subject=f"s-{what}", email=f"anita.{what}@corp.test", aid=f"_a-{what}"), what), rid)
        assert "#ticket=" in loc, loc
        d = c.post("/api/v1/auth/sso/exchange", json={"ticket": loc.split("#ticket=")[1]}).json()["data"]
        assert d["next"] == "/assignments" and d["provider"] == "saml:corp"
        u = d["user"]
        assert u["name"] == "Anita Desai" and u["team"] == "Enterprise Sales" and u["role"] == "manager"


def test_signature_attacks(corp):
    with TestClient(app) as c:
        rid = start(c)
        assert err(post(c, response_xml(rid).encode(), rid)) == "invalid_response"  # unsigned
        assert err(post(c, sign(response_xml(rid), key=OTHER_KEY, cert=OTHER_CERT), rid)) == "invalid_response"  # other key
        tampered = sign(response_xml(rid)).replace(b"anita@corp.test", b"admin@aalai.local")
        assert err(post(c, tampered, rid)) == "invalid_response"  # modified after signing

        # XML signature wrapping: keep the genuinely signed assertion, add an attacker assertion
        good = etree.fromstring(sign(response_xml(rid)))
        evil = etree.fromstring(response_xml(rid, email="admin@aalai.local", subject="evil", aid="_evil").encode())
        evil_a = evil.find("{urn:oasis:names:tc:SAML:2.0:assertion}Assertion")
        good.insert(2, evil_a)  # evil assertion first in document order
        assert err(post(c, etree.tostring(good), rid)) == "invalid_response"
        ext = etree.SubElement(good, "{urn:oasis:names:tc:SAML:2.0:protocol}Extensions")
        ext.append(good.findall("{urn:oasis:names:tc:SAML:2.0:assertion}Assertion")[1])  # hide the signed one
        assert err(post(c, etree.tostring(good), rid)) == "invalid_response"
        assert err(post(c, b"<!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]>" + sign(response_xml(rid)), rid)) == "invalid_response"


@pytest.mark.parametrize("kwargs", [
    {"audience": "https://other-sp.test/metadata"},
    {"recipient": "https://other-sp.test/acs"},
    {"minutes": -10},
    {"irt": "_someone_elses_request"},
])
def test_condition_checks(corp, kwargs):
    with TestClient(app) as c:
        rid = start(c)
        assert err(post(c, sign(response_xml(rid, **kwargs)), rid)) == "invalid_response"


def test_replay_and_unsolicited(corp, monkeypatch):
    with TestClient(app) as c:
        rid = start(c)
        body = sign(response_xml(rid, aid="_once", subject="s-replay", email="replay@corp.test"))
        assert "#ticket=" in post(c, body, rid)
        assert err(post(c, body, rid)) == "session_expired"  # the request was consumed
        rid2 = start(c)
        assert err(post(c, sign(response_xml(rid2, aid="_once", subject="s-replay", email="replay@corp.test")), rid2)) == "replayed"
        assert err(post(c, sign(response_xml(None, irt="", aid="_u1")), None)) == "unsolicited"
        monkeypatch.setenv("SAML_CORP_ALLOW_IDP_INITIATED", "true")
        assert "#ticket=" in post(c, sign(response_xml(None, irt="", aid="_u2", subject="s-idp", email="idp@corp.test")), None)


def test_deactivated_user_cannot_sign_in(corp):
    with TestClient(app) as c:
        rid = start(c)
        loc = post(c, sign(response_xml(rid, aid="_d1", subject="s-dis", email="dis@corp.test")), rid)
        token = c.post("/api/v1/auth/sso/exchange", json={"ticket": loc.split("#ticket=")[1]}).json()["data"]["token"]
        from app.db import engine
        from app.models import User
        from sqlmodel import Session, select
        with Session(engine) as db:
            u = db.exec(select(User).where(User.email == "dis@corp.test")).one()
            u.active = False
            db.add(u); db.commit()
        assert c.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        rid = start(c)
        assert err(post(c, sign(response_xml(rid, aid="_d2", subject="s-dis", email="dis@corp.test")), rid)) == "account_disabled"


def test_idp_metadata_parsing():
    body = "".join(l for l in CERT.decode().splitlines() if "-----" not in l)
    md = f"""<md:EntityDescriptor xmlns:md="urn:oasis:names:tc:SAML:2.0:metadata" xmlns:ds="http://www.w3.org/2000/09/xmldsig#" entityID="{IDP}">
      <md:IDPSSODescriptor protocolSupportEnumeration="urn:oasis:names:tc:SAML:2.0:protocol">
        <md:KeyDescriptor use="signing"><ds:KeyInfo><ds:X509Data><ds:X509Certificate>{body}</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>
        <md:KeyDescriptor use="encryption"><ds:KeyInfo><ds:X509Data><ds:X509Certificate>ZZZ</ds:X509Certificate></ds:X509Data></ds:KeyInfo></md:KeyDescriptor>
        <md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST" Location="{IDP}/post"/>
        <md:SingleSignOnService Binding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect" Location="{IDP}/redirect"/>
      </md:IDPSSODescriptor></md:EntityDescriptor>"""
    idp = saml.parse_metadata(md.encode())
    assert idp.entity_id == IDP and idp.sso_url == f"{IDP}/redirect" and idp.certs == (body,)
