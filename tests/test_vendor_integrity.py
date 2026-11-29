from pathlib import Path

MODULE_ROOT = Path(__file__).resolve().parent.parent
PKG_ROOT = MODULE_ROOT / "src" / "keyword_research"

VENDORED_FILES = [
    "connectors/_loader.py",
    "connectors/_http.py",
    "connectors/robots.py",
    "connectors/suggest.py",
    "connectors/firecrawl.py",
    "connectors/pageviews.py",
    "connectors/schema_lint.py",
    "connectors/psi.py",
    "connectors/openpagerank.py",
    "connectors/sitemap.py",
    "connectors/onpage.py",
    "connectors/linkgraph.py",
]


def test_all_vendored_files_exist():
    missing = [f for f in VENDORED_FILES if not (PKG_ROOT / f).is_file()]
    assert missing == [], f"missing vendored files: {missing}"


def test_vendor_md_records_source_commit():
    vendor_md = (MODULE_ROOT / "VENDOR.md").read_text(encoding="utf-8")
    assert "aaron-he-zhu/aaron-marketing-skills" in vendor_md
    assert "ffc7fd5441ae8e3e58e9b5809dc89009436f55fd" in vendor_md
    assert "Apache-2.0" in vendor_md


def test_loader_restricts_allowed_siblings():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "kw_research_loader_check", PKG_ROOT / "connectors" / "_loader.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module._ALLOWED_CONNECTOR_SIBLINGS == {"_http", "robots"}
