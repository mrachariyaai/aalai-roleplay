"""SCORM 1.2 package for a scenario.

The package is a thin launcher: it embeds the AALAI app (the learner signs in there), and when the
roleplay is scored the app posts the result to the launcher, which reports score and pass/fail to
the LMS through the SCORM runtime API.
"""
from __future__ import annotations

import io
import json
import zipfile
from html import escape
from xml.sax.saxutils import escape as xml_escape

from ..models import Scenario

MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="aalai_{sid}" version="1.0"
  xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.imsproject.org/xsd/imscp_rootv1p1p2 imscp_rootv1p1p2.xsd
                      http://www.adlnet.org/xsd/adlcp_rootv1p2 adlcp_rootv1p2.xsd">
  <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
  <organizations default="org_{sid}">
    <organization identifier="org_{sid}">
      <title>{title}</title>
      <item identifier="item_{sid}" identifierref="res_{sid}">
        <title>{title}</title>
        <adlcp:masteryscore>{mastery}</adlcp:masteryscore>
      </item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="res_{sid}" type="webcontent" adlcp:scormtype="sco" href="index.html">
      <file href="index.html"/>
    </resource>
  </resources>
</manifest>
"""

LAUNCHER = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  html,body{{margin:0;height:100%;font-family:system-ui,sans-serif;background:#f6f7fb}}
  #bar{{display:flex;gap:1rem;align-items:center;padding:.5rem 1rem;background:#12132a;color:#fff;font-size:14px}}
  #bar b{{color:#a99cff}} #status{{margin-left:auto;opacity:.85}}
  iframe{{border:0;width:100%;height:calc(100% - 38px);display:block}}
</style></head>
<body>
<div id="bar"><b>aalai</b><span>{title}</span><span id="status">Not started</span></div>
<iframe id="app" allow="microphone; autoplay" title="{title}"></iframe>
<script>
(function () {{
  var APP = {app_json}, SCENARIO = {sid_json}, MASTERY = {mastery};
  function findAPI(w) {{ for (var i = 0; w && i < 10; i++) {{ if (w.API) return w.API; if (w.parent === w) break; w = w.parent; }} return null; }}
  var api = findAPI(window) || (window.opener && findAPI(window.opener)), done = false;
  var status = document.getElementById("status");
  function set(k, v) {{ if (api) api.LMSSetValue(k, String(v)); }}
  if (api) {{
    api.LMSInitialize("");
    var st = api.LMSGetValue("cmi.core.lesson_status");
    if (!st || st === "not attempted") set("cmi.core.lesson_status", "incomplete");
    status.textContent = "Connected to LMS";
  }} else {{ status.textContent = "Preview (no LMS detected)"; }}
  var name = api ? api.LMSGetValue("cmi.core.student_name") : "";
  var src = APP + "/lms/launch/" + encodeURIComponent(SCENARIO) +
    "?lms_origin=" + encodeURIComponent(location.origin === "null" ? "*" : location.origin) +
    (name ? "&student=" + encodeURIComponent(name) : "");
  document.getElementById("app").src = src;
  var appOrigin = new URL(APP).origin;
  window.addEventListener("message", function (e) {{
    if (e.origin !== appOrigin || !e.data || e.data.type !== "aalai:result" || e.data.scenario_id !== SCENARIO) return;
    var score = Math.round(Number(e.data.score) || 0), passed = !!e.data.passed;
    set("cmi.core.score.min", 0); set("cmi.core.score.max", 100); set("cmi.core.score.raw", score);
    set("cmi.core.lesson_status", passed ? "passed" : "failed");
    set("cmi.suspend_data", JSON.stringify({{session: e.data.session_id, level: e.data.level, certificate: e.data.certificate || null}}).slice(0, 4000));
    if (api) api.LMSCommit("");
    status.textContent = "Score " + score + "/100 · " + (passed ? "Passed" : "Not yet passed (" + MASTERY + " needed) — you can try again");
  }});
  function finish() {{ if (api && !done) {{ done = true; api.LMSFinish(""); }} }}
  window.addEventListener("pagehide", finish); window.addEventListener("beforeunload", finish);
}})();
</script>
</body></html>
"""


def build_package(s: Scenario, app_url: str, mastery: int = 70) -> bytes:
    """Zip bytes of a SCORM 1.2 package that launches `s` in the AALAI app at `app_url`."""
    app_url = app_url.rstrip("/")
    files = {
        "imsmanifest.xml": MANIFEST.format(sid=s.id, title=xml_escape(s.title), mastery=int(mastery)),
        "index.html": LAUNCHER.format(title=escape(s.title), app_json=json.dumps(app_url), sid_json=json.dumps(s.id),
                                      mastery=int(mastery)),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
    return buf.getvalue()
