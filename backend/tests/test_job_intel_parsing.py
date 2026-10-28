import json
import socket

import pytest

from backend.plugins.modules.job_intel import parsing
from backend.plugins.modules.job_intel.parsing import (
    JOB_FIELDS,
    parse_jsonld_jobs,
    parse_liepin_search,
    validate_public_url,
)


def _ld(data) -> str:
    return f'<script type="application/ld+json">{json.dumps(data, ensure_ascii=False)}</script>'


def _fake_dns(mapping):
    def getaddrinfo(host, port, *args, **kwargs):
        if host not in mapping:
            raise socket.gaierror("not found")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in mapping[host]]

    return getaddrinfo


def test_validate_public_url_accepts_public_host(monkeypatch):
    monkeypatch.setattr(parsing.socket, "getaddrinfo", _fake_dns({"www.liepin.com": ["111.13.100.1"]}))
    assert validate_public_url("  https://www.liepin.com/zhaopin/?key=Excel#x ") == (
        "https://www.liepin.com/zhaopin/?key=Excel"
    )


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/a",
        "https://user:pw@example.com/",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://169.254.169.254/latest",
        "http://localhost:8000/",
        "http://internal.example/",
        "http://missing.example/",
    ],
)
def test_validate_public_url_rejects_unsafe(monkeypatch, url):
    monkeypatch.setattr(parsing.socket, "getaddrinfo", _fake_dns({"internal.example": ["8.8.8.8", "192.168.1.2"]}))
    with pytest.raises(ValueError):
        validate_public_url(url)


def test_parse_jsonld_graph_list_and_missing_fields():
    posting = {
        "@type": "JobPosting",
        "title": "Excel 数据分析",
        "description": "<p>负责报表</p><p>维护模型</p>",
        "hiringOrganization": {"@type": "Organization", "name": "示例公司", "sameAs": "https://ex.com"},
        "jobLocation": [{"address": {"addressRegion": "北京", "addressLocality": "朝阳区"}}],
        "baseSalary": {"currency": "CNY", "value": {"minValue": 20000, "maxValue": 30000, "unitText": "MONTH"}},
        "experienceRequirements": "3-5年",
        "employmentType": ["FULL_TIME"],
        "datePosted": "2026-10-01",
        "url": "/job/1.shtml",
    }
    html = (
        _ld({"@context": "https://schema.org", "@graph": [{"@type": "WebPage"}, posting]})
        + _ld([{"@type": "JobPosting", "title": "仅标题"}])
        + '<script type="application/ld+json">{broken</script>'
    )
    jobs = parse_jsonld_jobs(html, "https://www.liepin.com/job/1.shtml")
    assert len(jobs) == 2
    full, sparse = jobs
    assert set(JOB_FIELDS) <= set(full)
    assert full["company"] == "示例公司" and full["company_url"] == "https://ex.com/"
    assert full["location"] == "北京 朝阳区"
    assert full["salary_text"] == "20000-30000 CNY/MONTH"
    assert full["description"] == "负责报表\n维护模型"
    assert full["requirements"] == "3-5年"
    assert full["employment_type"] == "FULL_TIME"
    assert full["published_at"] == "2026-10-01"
    assert full["url"] == "https://www.liepin.com/job/1.shtml"
    assert full["evidence"] is posting or full["evidence"] == posting
    assert sparse["title"] == "仅标题"
    assert all(sparse[f] is None for f in JOB_FIELDS if f not in {"title", "url"})
    assert sparse["url"] == "https://www.liepin.com/job/1.shtml"


def _card(job_id: str, title: str, salary: str, company: str, host: str = "www.liepin.com") -> str:
    return f"""
    <div class="x jobCardPcContainer"><div class="jobDetailBox">
      <a href="https://{host}/job/{job_id}.shtml?pgRef=track&d_posi=0">
        <div><div class="z jobTitleBox"><div class="ellipsis-1" title="t">{title}</div>
          <div><span>【</span><span class="ellipsis-1">上海-浦东</span><span>】</span></div></div>
          <span>猎聘</span><span>{salary}</span></div>
        <div><span>3-5年</span><span>本科</span></div>
      </a>
      <div class="companyInfo"><span class="companyName ellipsis-1">{company}</span></div>
    </div></div>"""


def test_parse_liepin_search_dedupes_and_restricts_links():
    html = (
        _card("1983260849", "Payroll Accountant", "20-30k·17薪", "甲公司")
        + _card("1983260849", "重复", "1k", "重复公司")
        + _card("555", "外站", "10k", "外站公司", host="evil.example")
        + '<a href="/job/777.shtml">相对链接</a><a href="/company/1.shtml">公司页</a>'
    )
    jobs = parse_liepin_search(html, "https://www.liepin.com/zhaopin/?key=Excel")
    assert [j["url"] for j in jobs] == [
        "https://www.liepin.com/job/1983260849.shtml",
        "https://www.liepin.com/job/777.shtml",
    ]
    first = jobs[0]
    assert set(JOB_FIELDS) <= set(first)
    assert first["title"] == "Payroll Accountant"
    assert first["location"] == "上海-浦东"
    assert first["salary_text"] == "20-30k·17薪"
    assert first["company"] == "甲公司"
    assert first["source"] == "liepin_search" and "甲公司" in first["evidence"]
    assert first["description"] is None and first["published_at"] is None
    assert jobs[1]["title"] == "相对链接" and jobs[1]["company"] is None


def test_jsonld_dangerous_links_are_dropped():
    html = _ld({"@type": "JobPosting", "title": "x", "url": "javascript:alert(1)",
                "hiringOrganization": {"name": "c", "sameAs": "https://u:p@evil.example/"}})
    job = parse_jsonld_jobs(html, "https://jobs.example.com/a")[0]
    assert job["url"] == "https://jobs.example.com/a" and job["company_url"] is None
    assert parsing.safe_http_url("data:text/html,x") is None
    assert parsing.safe_http_url("/p?q=1", "https://a.example/x") == "https://a.example/p?q=1"
