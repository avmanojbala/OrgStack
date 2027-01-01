"""Metadata API tool: SOAP builders/parsers, safe unpacking, and the tab using a connected org's session."""

from __future__ import annotations

import base64
import io
import time
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from app.main_window import MainWindow
from database.db import Database
from database.models import Org
from integrations.oauth import TokenSet
from security.credential_store import MemoryCredentialStore
from services import mdapi
from services.auth_service import AuthResult

INSTANCE = "https://acme.my.salesforce.com"
TOKEN = "00D5g000001AbCd!AQEAQsecrettokenvalue123456"


def soap(inner: str) -> str:
    return ('<?xml version="1.0"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            f'xmlns="http://soap.sforce.com/2006/04/metadata"><soapenv:Body>{inner}</soapenv:Body></soapenv:Envelope>')


DESCRIBE = soap("<describeMetadataResponse><result>"
                "<metadataObjects><xmlName>CustomObject</xmlName><inFolder>false</inFolder><childXmlNames>CustomField</childXmlNames></metadataObjects>"
                "<metadataObjects><xmlName>ApexClass</xmlName><inFolder>false</inFolder></metadataObjects>"
                "</result></describeMetadataResponse>")
LIST = soap("<listMetadataResponse><result><fullName>Zed</fullName></result><result><fullName>Alpha</fullName></result>"
            "<result><fullName>Alpha</fullName></result></listMetadataResponse>")
RETRIEVE = soap("<retrieveResponse><result><done>false</done><id>09S5g00000ABCdeEAH</id><state>Queued</state></result></retrieveResponse>")


def make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def status_xml(done: bool, zip_bytes: bytes = b"", success: bool = True) -> str:
    if not done:
        return soap("<checkRetrieveStatusResponse><result><done>false</done><status>InProgress</status></result></checkRetrieveStatusResponse>")
    z = base64.b64encode(zip_bytes).decode()
    return soap(f"<checkRetrieveStatusResponse><result><done>true</done><status>Succeeded</status>"
                f"<success>{'true' if success else 'false'}</success><zipFile>{z}</zipFile></result></checkRetrieveStatusResponse>")


# -- service layer -------------------------------------------------------------------
def test_envelope_escapes_and_validation():
    env = mdapi.envelope("a<b>&", "<x/>").decode()
    assert "a&lt;b&gt;&amp;" in env and "<x/>" in env
    assert mdapi.endpoint_path("v62.0") == "/services/Soap/m/62.0"
    for bad in ("", "62", "v6", "v62.0/../x"):
        with pytest.raises(mdapi.MdapiError):
            mdapi.endpoint_path(bad)
    for bad in ("", "Apex Class", "a<b", "1x", "A;B"):
        with pytest.raises(mdapi.MdapiError):
            mdapi.check_type(bad)
    with pytest.raises(mdapi.MdapiError):
        mdapi.check_name("../x")
    with pytest.raises(mdapi.MdapiError):
        mdapi.status_body("bad id!")
    with pytest.raises(mdapi.MdapiError):
        mdapi.retrieve_body("ApexClass", ["A&B"], "v62.0")
    assert "<members>Folder/Name</members>" in mdapi.retrieve_body("Report", ["Folder/Name"], "v62.0")
    assert "<members>*</members>" in mdapi.retrieve_body("ApexClass", [], "v62.0")
    assert TOKEN not in mdapi.request_summary("ApexClass", ["A"], "v62.0")


def test_parsers():
    types = mdapi.parse_describe(DESCRIBE)
    assert [t.name for t in types] == ["ApexClass", "CustomObject"] and list(types[1].children) == ["CustomField"]
    assert mdapi.parse_list(LIST) == ["Alpha", "Zed"]
    assert mdapi.parse_retrieve_id(RETRIEVE) == "09S5g00000ABCdeEAH"
    assert mdapi.parse_status(status_xml(False)).done is False
    st = mdapi.parse_status(status_xml(True, make_zip({"package.xml": "<x/>"})))
    assert st.done and st.success and st.zip_bytes.startswith(b"PK")


def test_faults_and_hostile_xml():
    fault = soap("<soapenv:Fault><faultcode>sf:INVALID_SESSION_ID</faultcode><faultstring>INVALID_SESSION_ID: expired</faultstring></soapenv:Fault>")
    with pytest.raises(mdapi.MdapiError, match="Reconnect"):
        mdapi.parse_list(fault, 500)
    with pytest.raises(mdapi.MdapiError):
        mdapi.parse_list("<html>nope</html>", 503)
    with pytest.raises(mdapi.MdapiError):
        mdapi.parse_list('<!DOCTYPE x [<!ENTITY a "b">]><x>&a;</x>')
    with pytest.raises(mdapi.MdapiError):
        mdapi.parse_list("not xml at all")


def test_unpack_safe(tmp_path):
    now = datetime(2026, 1, 2, 3, 4, 5)
    dest, files = mdapi.unpack(make_zip({"unpackaged/classes/A.cls": "x", "unpackaged/package.xml": "<p/>"}),
                               tmp_path, "My Org/../x", "ApexClass", now)
    assert dest.parent.parent == tmp_path and all(str(f).startswith(str(dest)) for f in files) and len(files) == 2
    assert "/" not in dest.parent.name
    with pytest.raises(mdapi.MdapiError):
        mdapi.unpack(make_zip({"../../evil.txt": "x"}), tmp_path, "o", "ApexClass", now)
    with pytest.raises(mdapi.MdapiError):
        mdapi.unpack(b"not a zip", tmp_path, "o", "ApexClass", now)
    assert not (tmp_path.parent / "evil.txt").exists()


# -- UI ------------------------------------------------------------------------------
def wait_until(cond, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def deploy_xml(done: bool, success: bool = True, failures: str = "") -> str:
    if not done:
        return soap("<checkDeployStatusResponse><result><done>false</done><status>InProgress</status>"
                    "<numberComponentsDeployed>1</numberComponentsDeployed><numberComponentsTotal>2</numberComponentsTotal>"
                    "</result></checkDeployStatusResponse>")
    return soap(f"<checkDeployStatusResponse><result><done>true</done><status>{'Succeeded' if success else 'Failed'}</status>"
                f"<success>{'true' if success else 'false'}</success><checkOnly>true</checkOnly>"
                f"<numberComponentsDeployed>{2 if success else 0}</numberComponentsDeployed><numberComponentsTotal>2</numberComponentsTotal>"
                f"<numberComponentErrors>{0 if success else 1}</numberComponentErrors><details>{failures}</details>"
                "</result></checkDeployStatusResponse>")


@pytest.fixture
def win(qapp, monkeypatch):
    monkeypatch.setattr("ui.mdapi_tab.POLL_MS", 10)
    seen: list[httpx.Request] = []
    deploys: list[str] = []
    state = {"polls": 0, "dpolls": 0, "deploy_result": lambda done: deploy_xml(done)}
    zip_bytes = make_zip({"unpackaged/classes/Alpha.cls": "public class Alpha {}",
                          "unpackaged/classes/Alpha.cls-meta.xml": "<ApexClass><status>Active</status></ApexClass>",
                          "unpackaged/package.xml": "<Package/>"})

    def handler(r: httpx.Request):
        seen.append(r)
        if "/services/Soap/m/" not in r.url.path:
            return httpx.Response(404)
        body = r.content.decode()
        if "<describeMetadata" in body:
            return httpx.Response(200, text=DESCRIBE)
        if "<listMetadata" in body:
            return httpx.Response(200, text=LIST)
        if "<retrieve>" in body or "<retrieve " in body:
            return httpx.Response(200, text=RETRIEVE)
        if "<checkRetrieveStatus" in body:
            state["polls"] += 1
            return httpx.Response(200, text=status_xml(state["polls"] >= 2, zip_bytes))
        if "<deploy>" in body:
            deploys.append(body)
            return httpx.Response(200, text=soap("<deployResponse><result><done>false</done><id>0Af5g00000XyZabCAB</id></result></deployResponse>"))
        if "<checkDeployStatus" in body:
            state["dpolls"] += 1
            return httpx.Response(200, text=state["deploy_result"](state["dpolls"] >= 2))
        return httpx.Response(500, text="?")

    w = MainWindow(Database(":memory:"), MemoryCredentialStore(), lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    w.seen = seen
    w.deploys = deploys
    w.state = state
    org = w.orgs.add(Org(name="Acme", org_type="Production", login_url="https://login.salesforce.com",
                         auth_flow="Client Credentials", client_id="c"))
    w.auth.complete(AuthResult(org.id, TokenSet(TOKEN, INSTANCE, ""), "00D1", "u"))
    yield w
    QThreadPool.globalInstance().waitForDone(3000)
    w.close()


def test_full_flow_uses_connection_session(win, tmp_path):
    win.tools_panel.buttons["mdapi"].click()
    tab = win.workspace.current_tool()
    assert tab.tab_title() == "Metadata API"
    assert tab.org_box.count() == 1 and "not connected" not in tab.org_box.itemText(0)
    n_before = len(win.seen)
    tab.out_dir.setText(str(tmp_path))
    tab.load_types.click()
    assert wait_until(lambda: tab.type_box.count() == 2)
    tab.type_box.setCurrentText("ApexClass")
    tab.load_components.click()
    assert wait_until(lambda: tab.comp_list.count() == 2)
    tab.comp_list.item(0).setCheckState(tab.comp_list.item(0).checkState().__class__.Checked)
    assert tab.checked_names() == ["Alpha"] and "ApexClass:Alpha" in tab.request_line.text()
    tab.retrieve_button.click()
    assert wait_until(lambda: tab.file_list.count() == 3, 10)
    assert tab.file_list.item(0).text().endswith(".xml") and "Alpha" in tab.viewer.toPlainText() + tab.file_list.item(0).text()
    assert tab.copy_xml.isEnabled() and "Retrieved 3" in tab.status.text()
    assert any(p.name == "package.xml" for p in Path(tmp_path).rglob("package.xml"))
    # every call used the connected org's session via SOAP, and the token never reached history/console text
    soap_calls = win.seen[n_before:]
    assert soap_calls and all(r.url.host == "acme.my.salesforce.com" and r.method == "POST" for r in soap_calls)
    assert all(TOKEN in r.content.decode() and "Authorization" not in r.headers for r in soap_calls)
    assert win.history.list() == [] if hasattr(win, "history") and hasattr(win.history, "list") else True


def test_not_connected_org_is_blocked(win):
    org2 = win.orgs.add(Org(name="Other", org_type="Sandbox", login_url="https://test.salesforce.com",
                            auth_flow="Client Credentials", client_id="c"))
    win.tools_panel.buttons["mdapi"].click()
    tab = win.workspace.current_tool()
    idx = tab.org_box.findData(org2.id)
    assert idx >= 0 and "not connected" in tab.org_box.itemText(idx)
    tab.org_box.setCurrentIndex(idx)
    n = len(win.seen)
    tab.load_types.click()
    assert "Connect" in tab.status.text() and len(win.seen) == n


def test_fault_is_shown_without_token(win):
    win.tools_panel.buttons["mdapi"].click()
    tab = win.workspace.current_tool()
    tab.type_box.setEditText("Bad Type")
    tab.load_components.click()
    assert "Metadata type" in tab.status.text() or "type" in tab.status.text().lower()
    assert TOKEN not in tab.status.text()


# -- deploy builders / parsers / packer ------------------------------------------------
def test_deploy_builders_and_parsers(tmp_path):
    b = mdapi.deploy_body("QUJD", True, "RunLocalTests")
    assert "<checkOnly>true</checkOnly>" in b and "<testLevel>RunLocalTests</testLevel>" in b and "<singlePackage>true</singlePackage>" in b
    assert "<testLevel>" not in mdapi.deploy_body("QUJD")
    assert "<checkOnly>false</checkOnly>" in mdapi.deploy_body("QUJD", False)
    for bad in ("not base64!", "", "<x>"):
        with pytest.raises(mdapi.MdapiError):
            mdapi.deploy_body(bad)
    with pytest.raises(mdapi.MdapiError):
        mdapi.deploy_body("QUJD", True, "Everything")
    with pytest.raises(mdapi.MdapiError):
        mdapi.deploy_status_body("../x")
    assert "0Af5g00000XyZabCAB" in mdapi.deploy_status_body("0Af5g00000XyZabCAB")
    assert mdapi.parse_deploy_id(soap("<deployResponse><result><id>0Af5g00000XyZabCAB</id></result></deployResponse>")) == "0Af5g00000XyZabCAB"
    fail = deploy_xml(True, False, "<componentFailures><fullName>Alpha</fullName><componentType>ApexClass</componentType>"
                      "<lineNumber>3</lineNumber><problem>Unexpected token</problem></componentFailures>"
                      "<runTestResult><failures><name>T</name><methodName>m</methodName><message>boom</message></failures></runTestResult>")
    st = mdapi.parse_deploy_status(fail)
    assert st.done and not st.success and st.component_errors == 1
    assert [(p.kind, p.name, p.line) for p in st.problems] == [("Component", "Alpha", "3"), ("Test", "T.m", "")]
    assert not mdapi.parse_deploy_status(deploy_xml(False)).done


def test_pack_dir_roots_at_package_xml_and_skips_symlinks(tmp_path):
    root = tmp_path / "pkg"
    (root / "unpackaged" / "classes").mkdir(parents=True)
    (root / "unpackaged" / "package.xml").write_text("<Package/>")
    (root / "unpackaged" / "classes" / "A.cls").write_text("x")
    outside = tmp_path / "secret.txt"
    outside.write_text("nope")
    (root / "unpackaged" / "link.txt").symlink_to(outside)
    data, count = mdapi.pack_dir(root)
    names = sorted(zipfile.ZipFile(io.BytesIO(data)).namelist())
    assert names == ["classes/A.cls", "package.xml"] and count == 2
    with pytest.raises(mdapi.MdapiError):
        mdapi.pack_dir(tmp_path / "pkg" / "unpackaged" / "classes")


def test_check_xml():
    mdapi.check_xml("<a><b/></a>")
    for bad in ("<a>", '<!DOCTYPE a [<!ENTITY x "y">]><a/>'):
        with pytest.raises(mdapi.MdapiError):
            mdapi.check_xml(bad)


def test_console_omits_zip():
    from services.console_log import _ZIP
    assert _ZIP.sub("<ZipFile>[x]</ZipFile>", "<deploy><ZipFile>QUJD</ZipFile></deploy>") == "<deploy><ZipFile>[x]</ZipFile></deploy>"


# -- edit + deploy through the tab ------------------------------------------------------
def retrieved_tab(win, tmp_path):
    win.tools_panel.buttons["mdapi"].click()
    tab = win.workspace.current_tool()
    tab.out_dir.setText(str(tmp_path))
    tab.type_box.setEditText("ApexClass")
    tab.retrieve_button.click()
    assert wait_until(lambda: tab.file_list.count() == 3, 10)
    return tab


def type_text(tab, text):
    """Replace the viewer's content like a user typing (setPlainText would reset the modified flag)."""
    tab.viewer.selectAll()
    tab.viewer.insertPlainText(text)


def test_edit_save_validates_xml_and_prompts(win, tmp_path):
    tab = retrieved_tab(win, tmp_path)
    assert not tab.viewer.isReadOnly() and not tab.save_file.isEnabled()
    tab.file_list.setCurrentRow(0)
    path = tab._current_path
    assert path.suffix == ".xml"
    type_text(tab, "<Package><broken>")
    assert tab.is_dirty() and tab.save_file.isEnabled()
    assert tab.save_current() is False and "Not well-formed" in tab.status.text()
    assert path.read_text() != "<Package><broken>"
    type_text(tab, "<Package><ok/></Package>")
    assert tab.save_current() and path.read_text() == "<Package><ok/></Package>" and not tab.is_dirty()
    # switching away with unsaved changes asks; cancel keeps the file selected
    type_text(tab, "<Package><again/></Package>")
    tab.ask_unsaved = lambda name: "cancel"
    tab.file_list.setCurrentRow(1)
    assert tab.file_list.currentRow() == 0 and tab.is_dirty()
    tab.ask_unsaved = lambda name: "discard"
    tab.file_list.setCurrentRow(1)
    assert tab.file_list.currentRow() == 1 and not tab.is_dirty() and path.read_text() == "<Package><ok/></Package>"
    # never writes outside the retrieved folder
    tab._current_path = tmp_path / "elsewhere.xml"
    type_text(tab, "<a/>")
    assert tab.save_current() is False and not (tmp_path / "elsewhere.xml").exists()


def test_deploy_validate_only_flow(win, tmp_path):
    tab = retrieved_tab(win, tmp_path)
    assert tab.validate_only.isChecked() and tab.deploy_button.isEnabled()
    asked: list[tuple[str, str]] = []
    tab.confirm_deploy = lambda title, text: asked.append((title, text)) or False
    tab.deploy_button.click()
    assert asked and "VALIDATE" in asked[0][1] and "Acme" in asked[0][1] and "PRODUCTION" in asked[0][1]
    assert win.deploys == [] and "cancelled" in tab.status.text()
    tab.confirm_deploy = lambda title, text: True
    tab.deploy_button.click()
    assert wait_until(lambda: "Validation succeeded" in tab.status.text(), 10)
    assert len(win.deploys) == 1 and "<checkOnly>true</checkOnly>" in win.deploys[0]
    assert "Nothing was changed" in tab.status.text()
    # the posted zip is rooted at package.xml
    z64 = win.deploys[0].split("<ZipFile>")[1].split("</ZipFile>")[0]
    assert "package.xml" in zipfile.ZipFile(io.BytesIO(base64.b64decode(z64))).namelist()
    assert TOKEN not in tab.status.text() and not tab.deploy_results.isVisible()


def test_real_deploy_failure_lists_problems(win, tmp_path):
    tab = retrieved_tab(win, tmp_path)
    win.state["deploy_result"] = lambda done: deploy_xml(done, False, "<componentFailures><fullName>Alpha</fullName>"
        "<componentType>ApexClass</componentType><lineNumber>3</lineNumber><problem>Unexpected token</problem></componentFailures>")
    tab.validate_only.setChecked(False)
    tab.confirm_deploy = lambda title, text: "DEPLOY (this changes the org)" in text
    tab.deploy_button.click()
    assert wait_until(lambda: "Deployment failed" in tab.status.text(), 10)
    assert "<checkOnly>false</checkOnly>" in win.deploys[0]
    assert tab.deploy_results.count() == 1 and "Alpha:3" in tab.deploy_results.item(0).text()


def test_deploy_blocked_when_dirty_and_cancelled(win, tmp_path):
    tab = retrieved_tab(win, tmp_path)
    tab.file_list.setCurrentRow(0)
    type_text(tab, "<Package><x/></Package>")
    tab.ask_unsaved = lambda name: "cancel"
    tab.confirm_deploy = lambda title, text: True
    tab.deploy_button.click()
    assert win.deploys == []
