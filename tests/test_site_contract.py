from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SiteMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.label_depth = 0
        self.labelled_ids = set()
        self.controls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        element_id = attrs.get("id")
        if element_id:
            self.ids.append(element_id)
        if tag == "label":
            self.label_depth += 1
            if attrs.get("for"):
                self.labelled_ids.add(attrs["for"])
        if tag in ("input", "select", "textarea") and element_id:
            self.controls.append(element_id)
            if self.label_depth or attrs.get("aria-label"):
                self.labelled_ids.add(element_id)

    def handle_endtag(self, tag):
        if tag == "label" and self.label_depth:
            self.label_depth -= 1


class SiteContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "wrf.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "viewer.js").read_text(encoding="utf-8")
        cls.parser = SiteMarkup()
        cls.parser.feed(cls.html)

    def test_document_has_unique_ids(self):
        counts = Counter(self.parser.ids)
        duplicates = sorted(key for key, count in counts.items() if count > 1)
        self.assertEqual(duplicates, [])

    def test_literal_viewer_selectors_exist(self):
        referenced = set(re.findall(r"\$\(['\"]#([A-Za-z0-9_-]+)['\"]\)", self.js))
        missing = sorted(referenced - set(self.parser.ids))
        self.assertEqual(missing, [])

    def test_form_controls_have_accessible_names(self):
        missing = sorted(set(self.parser.controls) - self.parser.labelled_ids)
        self.assertEqual(missing, [])

    def test_viewer_script_is_versioned_for_cache_refresh(self):
        self.assertRegex(self.html, r'<script[^>]+src=["\']viewer\.js\?v=\d+["\']')

    def test_desktop_and_mobile_layouts_are_declared(self):
        self.assertRegex(self.html, r"@media\s*\(min-width:\s*981px\)")
        self.assertRegex(self.html, r"@media\s*\(max-width:\s*980px\)")
        self.assertIn("prefers-reduced-motion", self.html)

    def test_homepage_has_two_city_forecast_and_responsive_menu(self):
        html = (ROOT / "previsao.html").read_text(encoding="utf-8")
        self.assertIn('id="timeline-blumenau"', html)
        self.assertIn('id="timeline-pomerode"', html)
        self.assertIn('href="wrf.html"', html)
        self.assertIn('href="estacoes.html"', html)
        self.assertIn("max-width:560px", html)
        self.assertIn("previsao.js", html)
        self.assertIn("30 minutos", html)

    def test_site_root_opens_wrf_and_forecast_loads_on_demand(self):
        root = (ROOT / "index.html").read_text(encoding="utf-8")
        forecast_script = (ROOT / "previsao.js").read_text(encoding="utf-8")
        self.assertIn('window.location.replace("wrf.html")', root)
        self.assertIn("SLOT_COUNT = 13", forecast_script)
        self.assertIn("HALF_HOUR_MS", forecast_script)
        self.assertNotIn("setInterval(", forecast_script)

    def test_observations_are_queried_live_and_simepar_stamp_is_visible(self):
        forecast_html = (ROOT / "previsao.html").read_text(encoding="utf-8")
        forecast_script = (ROOT / "previsao.js").read_text(encoding="utf-8")
        self.assertIn('id="simepar-image"', forecast_html)
        self.assertIn("br-weather-radar-cappi-1", forecast_script)
        self.assertIn("GOES19-L2-CMI-1", forecast_script)
        self.assertIn("product1.jpeg", forecast_script)
        self.assertIn("/collections/", forecast_script)
        self.assertNotIn("OBSERVATIONS_URL", forecast_script)
        self.assertNotIn("raw.githubusercontent.com/adonaiiL/vale1km/previsao/data/previsao.json", forecast_script)

    def test_github_token_is_not_persisted(self):
        self.assertNotRegex(self.js, r"remember\(['\"]tk['\"]")
        self.assertNotRegex(self.js, r"(localStorage|sessionStorage)\.setItem\(['\"]token")
        self.assertIn("sessionStorage.removeItem('tk')", self.js)

    def test_workflow_dispatch_filters_undeclared_inputs(self):
        self.assertIn("const allowedInputs = new Set", self.js)
        self.assertIn("allowedInputs.has(key)", self.js)
        self.assertIn("inputs: { lat, lon, tempo, init:", self.js)
        self.assertIn("source_run_id: sourceRunId", self.js)

    def test_soundings_offer_csv_download_for_single_and_all_points(self):
        self.assertIn('id="download-sounding-format"', self.html)
        self.assertIn('value="csv">CSV para importar', self.html)
        self.assertIn('value="csv-completo">CSV completo', self.html)
        self.assertIn("entry?.sondagens_csv?.[state.point]", self.js)
        self.assertIn("entry?.sondagens_csv_completo?.[state.point]", self.js)
        self.assertIn("csvCompletoUrl", self.js)
        self.assertIn("state.manifest?.source_run_id", self.js)
        self.assertIn("source_run_id: sourceRunId", self.js)


    def test_legacy_domain_input_is_accepted_for_cached_viewers(self):
        workflow = (ROOT / ".github" / "workflows" / "vale1km.yml").read_text(encoding="utf-8")
        self.assertIn("      dominio:", workflow)
        self.assertIn('        default: "vale1km"', workflow)

    
    def test_pages_deploy_waits_for_artifact_propagation_and_retries(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy-site.yml").read_text(encoding="utf-8")
        self.assertIn("stable_reads >= 3", workflow)
        self.assertIn("sleep 15", workflow)
        self.assertIn("id: deploy_retry", workflow)
        self.assertIn("if: steps.deploy.outcome == 'failure'", workflow)


    def test_ui_only_publication_reuses_pages_results_without_searching_wrf_artifacts(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy-site.yml").read_text(encoding="utf-8")
        start = workflow.index('echo "Nenhum TAR WRF selecionado; avaliando a reutilização')
        end = workflow.index('if [[ -n "$OLD_ID" ]]; then', start)
        fallback = workflow[start:end]
        self.assertIn('if [[ "$UI_ONLY" != 1 ]]; then', fallback)
        self.assertIn("PAGES_BASE_URL", workflow)


if __name__ == "__main__":
    unittest.main()
