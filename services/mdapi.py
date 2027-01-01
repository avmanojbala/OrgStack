"""Salesforce Metadata API (SOAP) helpers: build requests, parse replies, unpack retrieved zips. No Qt, no I/O.

The org session token is only ever placed in the SOAP header by ``envelope`` at send time. Callers must not log or
display the returned XML (the Console redacts it).
"""

from __future__ import annotations

import base64
import binascii
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

NS_ENV = "http://schemas.xmlsoap.org/soap/envelope/"
NS_MD = "http://soap.sforce.com/2006/04/metadata"
MAX_UNZIPPED_BYTES = 500 * 1024 * 1024
MAX_FILES = 20000

_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_NAME = re.compile(r"^[A-Za-z0-9_$@][A-Za-z0-9_.\-/ $@]*$")


class MdapiError(ValueError):
    """User-facing problem; messages never contain tokens."""


def endpoint_path(version: str) -> str:
    return f"/services/Soap/m/{version_number(version)}"


def version_number(version: str) -> str:
    v = (version or "").strip().lstrip("vV")
    if not re.fullmatch(r"\d{2,3}\.0", v):
        raise MdapiError("Invalid API version.")
    return v


def check_type(mtype: str) -> str:
    if not _TYPE.match(mtype or ""):
        raise MdapiError("Enter a metadata type such as ApexClass.")
    return mtype


def check_name(name: str) -> str:
    if not _NAME.match(name or "") or ".." in name:
        raise MdapiError(f"Unsupported component name: {name!r}")
    return name


def envelope(session_id: str, body: str) -> bytes:
    """Wrap a Metadata API operation. ``body`` is trusted markup built in this module."""
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<soapenv:Envelope xmlns:soapenv="{NS_ENV}" xmlns="{NS_MD}">'
        f"<soapenv:Header><SessionHeader><sessionId>{escape(session_id)}</sessionId></SessionHeader></soapenv:Header>"
        f"<soapenv:Body>{body}</soapenv:Body></soapenv:Envelope>"
    )
    return xml.encode("utf-8")


def describe_body(version: str) -> str:
    return f"<describeMetadata><asOfVersion>{version_number(version)}</asOfVersion></describeMetadata>"


def list_body(mtype: str, version: str) -> str:
    return (f"<listMetadata><queries><type>{check_type(mtype)}</type></queries>"
            f"<asOfVersion>{version_number(version)}</asOfVersion></listMetadata>")


def retrieve_body(mtype: str, names: list[str], version: str) -> str:
    v = version_number(version)
    members = "".join(f"<members>{escape(check_name(n))}</members>" for n in names) or "<members>*</members>"
    return (f"<retrieve><retrieveRequest><apiVersion>{v}</apiVersion><singlePackage>true</singlePackage>"
            f"<unpackaged><types>{members}<name>{check_type(mtype)}</name></types><version>{v}</version></unpackaged>"
            "</retrieveRequest></retrieve>")


def status_body(process_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9]{15,18}", process_id or ""):
        raise MdapiError("Unexpected retrieve id from the org.")
    return f"<checkRetrieveStatus><asyncProcessId>{process_id}</asyncProcessId><includeZip>true</includeZip></checkRetrieveStatus>"


TEST_LEVELS = ("Default", "NoTestRun", "RunLocalTests", "RunAllTestsInOrg")
MAX_DEPLOY_ZIP_BYTES = 39 * 1024 * 1024


def deploy_body(zip_b64: str, check_only: bool = True, test_level: str = "Default") -> str:
    """``deploy`` operation. Defaults to validate-only. ``zip_b64`` must be base64 produced by ``pack_dir``."""
    if test_level not in TEST_LEVELS:
        raise MdapiError("Unknown test level.")
    if not re.fullmatch(r"[A-Za-z0-9+/=]+", zip_b64 or ""):
        raise MdapiError("The deployment package was not valid.")
    level = "" if test_level == "Default" else f"<testLevel>{test_level}</testLevel>"
    return (f"<deploy><ZipFile>{zip_b64}</ZipFile><DeployOptions><checkOnly>{'true' if check_only else 'false'}</checkOnly>"
            f"<rollbackOnError>true</rollbackOnError><singlePackage>true</singlePackage>{level}</DeployOptions></deploy>")


def deploy_status_body(process_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9]{15,18}", process_id or ""):
        raise MdapiError("Unexpected deploy id from the org.")
    return (f"<checkDeployStatus><asyncProcessId>{process_id}</asyncProcessId>"
            "<includeDetails>true</includeDetails></checkDeployStatus>")


def request_summary(mtype: str, names: list[str], version: str) -> str:
    """Human-readable description of what will be sent (no token)."""
    try:
        v = version_number(version)
    except MdapiError:
        v = "?"
    what = ", ".join(f"{mtype}:{n}" for n in names[:5]) + (f" … (+{len(names) - 5})" if len(names) > 5 else "") if names else f"{mtype}:*"
    return f"POST /services/Soap/m/{v}  retrieve  {what or '<Type>'}"


# ----------------------------------------------------------------------------- parsing
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _root(text: str) -> ET.Element:
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise MdapiError("Unexpected response from the org.")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise MdapiError("The org did not return a Metadata API (SOAP) response.") from exc


def _child_text(el: ET.Element, name: str) -> str:
    for c in el:
        if _local(c.tag) == name:
            return (c.text or "").strip()
    return ""


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


def _result(text: str, status: int = 200) -> ET.Element:
    """Return the ``result`` element, raising ``MdapiError`` for SOAP faults and HTTP errors."""
    root = _root(text)
    for el in root.iter():
        if _local(el.tag) == "Fault":
            code, msg = _child_text(el, "faultcode"), _child_text(el, "faultstring")
            if "INVALID_SESSION_ID" in code + msg:
                raise MdapiError("The org session expired or was rejected. Reconnect the org and try again.")
            raise MdapiError(_clean(msg or code or "Salesforce returned a fault."))
    for el in root.iter():
        if _local(el.tag) == "result":
            return el
    if status >= 400:
        raise MdapiError(f"Salesforce returned HTTP {status}.")
    return ET.Element("result")


def _clean(msg: str) -> str:
    from security.redact import redact

    return redact(msg)[:400]


@dataclass(frozen=True)
class MetadataType:
    name: str
    in_folder: bool = False
    children: tuple[str, ...] = ()


def parse_describe(text: str, status: int = 200) -> list[MetadataType]:
    res = _result(text, status)
    out = [MetadataType(_child_text(o, "xmlName"), _child_text(o, "inFolder") == "true",
                        tuple(c.text or "" for c in _children(o, "childXmlNames")))
           for o in _children(res, "metadataObjects") if _child_text(o, "xmlName")]
    if not out:
        raise MdapiError("No metadata types were returned.")
    return sorted(out, key=lambda t: t.name.lower())


def parse_list(text: str, status: int = 200) -> list[str]:
    _result(text, status)  # raises on faults
    names = {_child_text(el, "fullName") for el in _root(text).iter() if _local(el.tag) == "result"}
    return sorted(names - {""}, key=str.lower)


def parse_retrieve_id(text: str, status: int = 200) -> str:
    pid = _child_text(_result(text, status), "id")
    if not pid:
        raise MdapiError("The org did not start the retrieve.")
    return pid


def parse_deploy_id(text: str, status: int = 200) -> str:
    res = _result(text, status)
    pid = _child_text(res, "id")
    if not pid:
        raise MdapiError("Salesforce did not return a deploy id.")
    return pid


@dataclass(frozen=True)
class DeployProblem:
    kind: str  # "Component" or "Test"
    name: str
    type: str
    line: str
    message: str


@dataclass
class DeployStatus:
    done: bool
    success: bool = False
    state: str = ""
    check_only: bool = False
    components_deployed: int = 0
    components_total: int = 0
    component_errors: int = 0
    tests_run: int = 0
    test_errors: int = 0
    message: str = ""
    problems: list[DeployProblem] = field(default_factory=list)


def _int(text: str) -> int:
    try:
        return int(float(text))
    except ValueError:
        return 0


def parse_deploy_status(text: str, status: int = 200) -> DeployStatus:
    res = _result(text, status)
    st = DeployStatus(
        _child_text(res, "done") == "true", _child_text(res, "success") == "true", _child_text(res, "status"),
        _child_text(res, "checkOnly") == "true", _int(_child_text(res, "numberComponentsDeployed")),
        _int(_child_text(res, "numberComponentsTotal")), _int(_child_text(res, "numberComponentErrors")),
        _int(_child_text(res, "numberTestsCompleted")), _int(_child_text(res, "numberTestErrors")),
        _clean(_child_text(res, "errorMessage")),
    )
    for el in res.iter():
        name = _local(el.tag)
        if name == "componentFailures":
            st.problems.append(DeployProblem("Component", _clean(_child_text(el, "fullName")), _clean(_child_text(el, "componentType")),
                                             _clean(_child_text(el, "lineNumber")), _clean(_child_text(el, "problem"))))
        elif name == "failures" and _child_text(el, "message"):
            st.problems.append(DeployProblem("Test", _clean(f"{_child_text(el, 'name')}.{_child_text(el, 'methodName')}".strip(".")),
                                             "ApexTest", "", _clean(_child_text(el, "message"))))
    return st


@dataclass
class RetrieveStatus:
    done: bool
    success: bool = False
    state: str = ""
    zip_bytes: bytes = b""
    messages: list[str] = field(default_factory=list)


def parse_status(text: str, status: int = 200) -> RetrieveStatus:
    res = _result(text, status)
    if _child_text(res, "done") != "true":
        return RetrieveStatus(False, state=_child_text(res, "status"))
    msgs = [_clean(f"{_child_text(m, 'fileName')}: {_child_text(m, 'problem')}") for m in _children(res, "messages")]
    err = _child_text(res, "errorMessage")
    if err:
        msgs.insert(0, _clean(err))
    ok = _child_text(res, "success") == "true"
    z = _child_text(res, "zipFile")
    try:
        data = base64.b64decode(z, validate=False) if z else b""
    except (binascii.Error, ValueError) as exc:
        raise MdapiError("The retrieved package could not be decoded.") from exc
    return RetrieveStatus(True, ok, _child_text(res, "status"), data, msgs)


# ----------------------------------------------------------------------------- saving
def safe_folder(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "org"


def unpack(zip_bytes: bytes, base_dir: Path, org_name: str, mtype: str, now: datetime | None = None) -> tuple[Path, list[Path]]:
    """Extract a retrieve zip under ``base_dir/<org>/<Type>-<timestamp>``; guards against zip-slip and bombs."""
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    dest = Path(base_dir) / safe_folder(org_name) / f"{check_type(mtype)}-{stamp}"
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise MdapiError("The retrieved package was not a valid zip.") from exc
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
        raise MdapiError("The retrieved package is too large to unpack.")
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    written: list[Path] = []
    for info in infos:
        target = (dest / info.filename).resolve()
        if root not in target.parents:
            raise MdapiError("The retrieved package contained an unsafe path; nothing more was extracted.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(zf.read(info))
        written.append(target)
    return root, written


# ----------------------------------------------------------------------------- packing for deploy
def find_package_root(folder: Path) -> Path:
    """The shallowest directory (within 3 levels) that contains ``package.xml``."""
    folder = Path(folder)
    if (folder / "package.xml").is_file():
        return folder
    for depth in (1, 2, 3):
        hits = sorted(p.parent for p in folder.glob("/".join(["*"] * (depth - 1) + ["package.xml"])) if p.is_file())
        if hits:
            return hits[0]
    raise MdapiError("No package.xml was found in the retrieved folder, so it cannot be deployed.")


def pack_dir(folder: Path) -> tuple[bytes, int]:
    """Zip the package rooted at ``package.xml``; skips symlinks. Returns ``(zip_bytes, file_count)``."""
    root = find_package_root(folder).resolve()
    buf = io.BytesIO()
    count = total = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            resolved = path.resolve()
            if root not in resolved.parents:
                continue
            count += 1
            total += resolved.stat().st_size
            if count > MAX_FILES or total > MAX_UNZIPPED_BYTES:
                raise MdapiError("The package is too large to deploy.")
            zf.write(resolved, resolved.relative_to(root).as_posix())
    data = buf.getvalue()
    if len(data) > MAX_DEPLOY_ZIP_BYTES:
        raise MdapiError("The package exceeds Salesforce's 39 MB deploy limit.")
    return data, count


def encode_zip(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def check_xml(text: str) -> None:
    """Raise ``MdapiError`` if ``text`` is not well-formed XML or declares a DOCTYPE/ENTITY."""
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise MdapiError("DOCTYPE/ENTITY declarations are not allowed in metadata files.")
    try:
        ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as exc:
        raise MdapiError(f"Not well-formed XML: {exc}") from exc
