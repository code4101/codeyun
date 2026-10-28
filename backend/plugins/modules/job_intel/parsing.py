"""公开岗位页面的纯解析函数：URL 安全校验、JSON-LD JobPosting 与猎聘公开列表。

所有岗位解析函数返回同一字段集合（见 ``JOB_FIELDS``），缺失字段统一为 ``None``，
不推断、不虚构；``evidence`` 保留原始证据（JSON-LD 对象或列表卡片文本）。
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

JOB_FIELDS = (
    "title",
    "company",
    "company_url",
    "location",
    "salary_text",
    "description",
    "requirements",
    "employment_type",
    "published_at",
    "url",
)

LIEPIN_HOSTS = frozenset({"www.liepin.com", "liepin.com"})
_LIEPIN_JOB_PATH = re.compile(r"^/job/(\d+)\.shtml$")
_SALARY_RE = re.compile(r"\d\s*[-~]?\s*\d*\s*[kK万千元]|薪|面议")


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def validate_public_url(url: str) -> str:
    """校验并返回可安全抓取的公网 URL（去首尾空白、去 fragment）。

    规则：仅 ``http``/``https``；必须有主机名；不得携带用户名或密码；主机为 IP 字面量时
    必须是全局单播地址；主机为域名时其全部 DNS 解析结果都必须是全局单播地址
    （拒绝 localhost、私网、链路本地、保留、组播等），解析失败同样拒绝。
    不合格时抛出 ``ValueError``。
    """
    text = str(url or "").strip()
    parts = urlsplit(text)
    if parts.scheme.lower() not in {"http", "https"}:
        raise ValueError(f"仅支持 http/https URL: {text!r}")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL 不得包含用户名或密码")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise ValueError(f"URL 缺少主机名: {text!r}")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError(f"URL 端口无效: {text!r}") from exc
    if host.lower() == "localhost" or host.lower().endswith(".localhost"):
        raise ValueError(f"拒绝本地地址: {host}")
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        addresses = [host]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, port or 443, proto=socket.IPPROTO_TCP)
        except (socket.gaierror, UnicodeError) as exc:
            raise ValueError(f"无法解析主机: {host}") from exc
        addresses = [str(info[4][0]) for info in infos]
        if not addresses:
            raise ValueError(f"无法解析主机: {host}")
    blocked = [addr for addr in addresses if not _is_public_ip(addr)]
    if blocked:
        raise ValueError(f"拒绝非公网地址: {host} -> {', '.join(blocked)}")
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, ""))


def safe_http_url(value: Any, base: str | None = None) -> str | None:
    """Return an absolute ``http(s)`` URL without credentials, or ``None``.

    Pure syntax check for links taken from page content (no DNS): rejects ``javascript:``,
    ``data:``, credentials, missing hosts and control characters. Use
    ``validate_public_url`` before *navigating*; use this before *storing/showing* links.
    """
    text = str(value or "").strip()
    if not text or re.search(r"[\x00-\x20\x7f]", text):
        return None
    if base:
        text = urljoin(base, text)
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 - raises on an invalid port
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return urlunsplit((parts.scheme.lower(), parts.netloc, parts.path or "/", parts.query, parts.fragment))


def _empty_job(url: str | None, source: str) -> dict[str, Any]:
    job: dict[str, Any] = {field: None for field in JOB_FIELDS}
    job.update(url=url, source=source, evidence=None)
    return job


def _clean(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value)
    if "<" in text and ">" in text:
        text = BeautifulSoup(text, "lxml").get_text("\n")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text or None


def _types(node: dict[str, Any]) -> set[str]:
    raw = node.get("@type")
    values = raw if isinstance(raw, list) else [raw]
    return {str(v).rsplit("/", 1)[-1] for v in values if v}


def _iter_nodes(data: Any):
    if isinstance(data, list):
        for item in data:
            yield from _iter_nodes(item)
    elif isinstance(data, dict):
        yield data
        if "@graph" in data:
            yield from _iter_nodes(data["@graph"])


def _first(value: Any) -> Any:
    return value[0] if isinstance(value, list) and value else value


def _location(value: Any) -> str | None:
    names: list[str] = []
    for place in value if isinstance(value, list) else [value]:
        if isinstance(place, str):
            names.append(place)
            continue
        if not isinstance(place, dict):
            continue
        address = place.get("address", place)
        if isinstance(address, str):
            names.append(address)
        elif isinstance(address, dict):
            bits = [
                _clean(address.get(key))
                for key in ("addressRegion", "addressLocality", "streetAddress")
            ]
            joined = " ".join(dict.fromkeys(b for b in bits if b))
            names.append(joined or _clean(place.get("name")) or "")
    result = "; ".join(n for n in dict.fromkeys(_clean(n) for n in names) if n)
    return result or None


def _salary(value: Any) -> str | None:
    value = _first(value)
    if not isinstance(value, dict):
        return _clean(value)
    currency = _clean(value.get("currency"))
    amount = value.get("value")
    if not isinstance(amount, dict):
        text = _clean(amount)
        return " ".join(b for b in (text, currency) if b) or None
    low, high = _clean(amount.get("minValue")), _clean(amount.get("maxValue"))
    single = _clean(amount.get("value"))
    span = f"{low}-{high}" if low and high else (low or high or single)
    if not span:
        return None
    unit = _clean(amount.get("unitText"))
    return " ".join(b for b in (span, currency) if b) + (f"/{unit}" if unit else "")


def _text_list(value: Any) -> str | None:
    items = value if isinstance(value, list) else [value]
    texts = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("name") or item.get("description") or item.get("credentialCategory")
        text = _clean(item)
        if text:
            texts.append(text)
    return "; ".join(texts) or None


def parse_jsonld_jobs(html: str, page_url: str) -> list[dict[str, Any]]:
    """从页面 ``<script type="application/ld+json">`` 中提取 schema.org JobPosting。

    支持顶层对象、顶层列表与 ``@graph`` 嵌套；非法 JSON 块被跳过。每条结果含 ``JOB_FIELDS``
    全部字段（缺失为 ``None``）、``source="jsonld"`` 以及 ``evidence``（原始 JobPosting 对象）。
    ``requirements`` 合并 qualifications / experienceRequirements / educationRequirements /
    skills；``url`` 取 JobPosting 的 url（相对地址按 ``page_url`` 补全），缺失或非 http(s)
    安全链接时用 ``page_url``；``company_url`` 仅保留 ``safe_http_url`` 通过的链接，否则 ``None``。
    """
    soup = BeautifulSoup(html or "", "lxml")
    jobs: list[dict[str, Any]] = []
    for script in soup.find_all("script", type=re.compile(r"ld\+json", re.I)):
        try:
            data = json.loads(script.string or script.get_text() or "", strict=False)
        except ValueError:
            continue
        for node in _iter_nodes(data):
            if "JobPosting" not in _types(node):
                continue
            job = _empty_job(safe_http_url(_clean(_first(node.get("url"))), page_url) or page_url, "jsonld")
            org = _first(node.get("hiringOrganization"))
            if isinstance(org, dict):
                job["company"] = _clean(org.get("name"))
                job["company_url"] = safe_http_url(_clean(_first(org.get("sameAs") or org.get("url"))), page_url)
            else:
                job["company"] = _clean(org)
            requirements = [
                _text_list(node.get(key))
                for key in ("qualifications", "experienceRequirements", "educationRequirements", "skills")
            ]
            job.update(
                title=_clean(node.get("title") or node.get("name")),
                location=_location(node.get("jobLocation")),
                salary_text=_salary(node.get("baseSalary") or node.get("estimatedSalary")),
                description=_clean(node.get("description")),
                requirements="\n".join(r for r in requirements if r) or None,
                employment_type=_text_list(node.get("employmentType")),
                published_at=_clean(node.get("datePosted")),
                evidence=node,
            )
            jobs.append(job)
    return jobs


def normalize_liepin_job_url(href: str, page_url: str) -> str | None:
    """把猎聘岗位链接规范为 ``https://www.liepin.com/job/<id>.shtml``；非同站详情链接返回 ``None``。"""
    parts = urlsplit(urljoin(page_url, href or ""))
    if parts.scheme not in {"http", "https"} or (parts.hostname or "").lower() not in LIEPIN_HOSTS:
        return None
    match = _LIEPIN_JOB_PATH.match(parts.path)
    return f"https://www.liepin.com/job/{match.group(1)}.shtml" if match else None


def parse_liepin_search(html: str, page_url: str) -> list[dict[str, Any]]:
    """解析猎聘公开搜索列表页，返回按页面顺序去重的岗位摘要。

    仅保留同站详情链接（``www.liepin.com/job/<数字>.shtml``，去掉跟踪查询参数）；按规范 URL
    去重。字段与 ``parse_jsonld_jobs`` 一致：列表页可得 title / company / location /
    salary_text / url，其余为 ``None``；``source="liepin_search"``，``evidence`` 为卡片纯文本。
    """
    soup = BeautifulSoup(html or "", "lxml")
    jobs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        url = normalize_liepin_job_url(anchor["href"], page_url)
        if not url or url in seen:
            continue
        seen.add(url)
        card = anchor.find_parent(class_="jobCardPcContainer") or anchor
        job = _empty_job(url, "liepin_search")
        title_box = anchor.select_one(".jobTitleBox")
        if title_box:
            title_node = title_box.find(class_="ellipsis-1")
            job["title"] = _clean(title_node.get_text(" ")) if title_node else None
            location_node = title_box.select_one("span.ellipsis-1")
            job["location"] = _clean(location_node.get_text()) if location_node else None
        else:
            job["title"] = _clean(anchor.get("title") or anchor.get_text(" "))
        for span in anchor.find_all("span"):
            if title_box and title_box in span.parents:
                continue
            text = _clean(span.get_text())
            if text and _SALARY_RE.search(text):
                job["salary_text"] = text
                break
        company_node = card.select_one(".companyName")
        job["company"] = _clean(company_node.get_text()) if company_node else None
        job["evidence"] = _clean(card.get_text("\n"))
        jobs.append(job)
    return jobs
