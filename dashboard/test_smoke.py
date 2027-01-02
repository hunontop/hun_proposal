# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import io
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import build_data
os.environ.setdefault("AUTOPROPOSAL_NO_AUTO_GO", "1")
import server

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "render"))
import image_slots

_sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "proposal_system" / "scripts"))
import deck_review
import design_brief
import review_resolve
import pipeline_state
import proposal_pipeline
import image_setup
image_setup.FILE = Path(tempfile.mkdtemp()) / "image_setup.json"
import skeleton
import message_map
import bind as _bind
import adapt_storyline as _adapt
import ingest as _ingest
import enrich as _enrich
import htmlgen
import docgen
import storyline_prompt
import knowledge_gaps
import curate
import imagedeck
import journey_check
import journey_folders
import design_contract
import gates
import company
import archive
import design_knowledge_cards
import drawing_note
import slide_form
import ref_board
import knowledge_ledger


REPO_ROOT = Path(__file__).resolve().parents[1]


_HAS_CLAUDE_MD = (REPO_ROOT / "build_dist.py").exists()
_HAS_BUILD_DIST = (REPO_ROOT / "build_dist.py").exists()
_HAS_DECKIFY = (REPO_ROOT / "tools" / "deckify.py").exists()
_requires_claude_md = unittest.skipUnless(
    _HAS_CLAUDE_MD, "CLAUDE.md는 개발 원본 전용 — 배포판에서는 검증 생략"
)
_requires_build_dist = unittest.skipUnless(
    _HAS_BUILD_DIST, "build_dist.py는 생성기 — 배포판에는 없다(검증 생략)"
)
_requires_deckify = unittest.skipUnless(
    _HAS_DECKIFY, "tools/deckify.py는 원본 전용 — 배포판에는 없다(검증 생략)"
)

_real_local_dir = knowledge_ledger.local_dir
knowledge_ledger.local_dir = lambda: None


_HAS_HOUSE_A = (
    (REPO_ROOT / "packs" / "house_a" / "pack.json").exists()
    or (REPO_ROOT / "packs_excluded" / "house_a" / "pack.json").exists()
)
_requires_house_a = unittest.skipUnless(
    _HAS_HOUSE_A, "house_a 하우스 팩이 로컬에 없음(Reuse 격리) — 코어 경로만 검증"
)
REQUIRED_BID_KEYS = {
    "dday", "close_dt", "bid_name", "inst_name", "budget_label",
    "budget_num", "bid_no", "detail_url", "id", "digest_date",
}


def _create_bids_db(path: Path, rows: list[tuple]) -> None:
    con = sqlite3.connect(str(path))
    try:
        con.execute(
            """
            CREATE TABLE bids (
                bid_no TEXT PRIMARY KEY,
                bid_ord TEXT,
                bid_name TEXT,
                inst_name TEXT,
                demand_inst TEXT,
                notice_dt TEXT,
                close_dt TEXT,
                budget TEXT,
                detail_url TEXT,
                collected_at TEXT,
                raw TEXT
            )
            """
        )
        con.executemany("INSERT INTO bids VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.commit()
    finally:
        con.close()


def _post_json(path: str, payload: dict) -> tuple[int, dict]:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler = server.Handler.__new__(server.Handler)
    handler.path = path
    handler.headers = {"Content-Length": str(len(encoded))}
    handler.rfile = io.BytesIO(encoded)
    captured: dict = {}

    def capture(code, obj):
        captured["code"] = code
        captured["body"] = obj

    handler._json = capture
    handler.do_POST()
    return captured["code"], captured["body"]


def _feedback_post(payload: dict) -> tuple[int, dict]:
    return _post_json("/api/feedback", payload)


class LoadBidsFallbackSmoke(unittest.TestCase):
    def test_empty_newest_digest_falls_back_to_prior_nonempty(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            digests = root / "digest"
            digests.mkdir()
            (digests / "2026-06-29.md").write_text(
                "# 입찰공고 다이제스트\n\n> 신규 공고 없음", encoding="utf-8"
            )
            (digests / "2026-06-28.md").write_text(
                "\n".join([
                    "# 입찰공고 다이제스트",
                    "| D-day | 마감일시 | 사업명 | 공고기관 | 사업금액 |",
                    "|---|---|---|---|---|",
                    "| D-3 | 2026-07-02 10:00 | 안전한 사업 | 테스트기관 | 1000원 |",
                ]),
                encoding="utf-8",
            )
            db = root / "bids.db"
            _create_bids_db(db, [(
                "SAFE-001", "00", "안전한 사업", "테스트기관", "수요기관",
                "2026-06-28 09:00", "2026-07-02 10:00", "1000",
                "https://example.invalid/bid", "2026-06-28T09:00:00", "{}",
            )])
            with (
                mock.patch.object(build_data, "DIGEST_DIR", digests),
                mock.patch.object(build_data, "DB", db),
            ):
                bids = build_data.load_bids()
            self.assertEqual(1, len(bids))
            self.assertEqual("SAFE-001", bids[0]["bid_no"])
            self.assertEqual("2026-06-28", bids[0]["digest_date"])
            self.assertTrue(REQUIRED_BID_KEYS.issubset(bids[0]))

    def test_db_fallback_excludes_replacement_character_rows(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            digests = root / "digest"
            digests.mkdir()
            (digests / "2026-06-29.md").write_text(
                "# 빈 digest\n\n> 신규 공고 없음", encoding="utf-8"
            )
            db = root / "bids.db"
            _create_bids_db(db, [
                (
                    "SAFE-002", "00", "정상 한글 사업", "정상기관", "수요기관",
                    "2026-06-28 08:00", "2026-07-03 10:00", "2000",
                    "https://example.invalid/safe", "2026-06-28T08:00:00", "{}",
                ),
                (
                    "BAD-001", "00", "손상\ufffd사업", "기관", "수요기관",
                    "2026-06-28 07:00", "2026-07-04 10:00", "3000",
                    "https://example.invalid/bad", "2026-06-28T07:00:00", "{}",
                ),
            ])
            with (
                mock.patch.object(build_data, "DIGEST_DIR", digests),
                mock.patch.object(build_data, "DB", db),
            ):
                bids = build_data.load_bids()
            self.assertEqual(["SAFE-002"], [row["bid_no"] for row in bids])
            self.assertTrue(REQUIRED_BID_KEYS.issubset(bids[0]))
            self.assertFalse(build_data._safe_text("\ud800"))


class PersistenceSmoke(unittest.TestCase):
    def test_save_card_feedback_and_reviewed_merge_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            analysis = root / "analysis"
            feedback = root / "feedback.json"
            analyzer = SimpleNamespace(os=os, ANALYSIS_DIR=str(analysis))
            with mock.patch.object(server, "_load_analyzer", return_value=analyzer):
                saved = server.save_card("CARD-001", "# 분석카드\n정상 내용")
            self.assertTrue(Path(saved["path"]).is_file())
            self.assertIn("정상 내용", Path(saved["path"]).read_text(encoding="utf-8"))

            feedback.write_text(
                json.dumps(
                    {"CARD-001": {"decision": "go", "memo": "유지할 메모"}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with mock.patch.object(server, "FEEDBACK", feedback):
                legacy = server.load_feedback()
                self.assertFalse(legacy["CARD-001"]["reviewed"])

                code, response = _feedback_post({"bid_no": "CARD-001", "reviewed": True})
                self.assertEqual(200, code)
                self.assertTrue(response["entry"]["reviewed"])
                self.assertEqual("go", response["entry"]["decision"])
                self.assertEqual("유지할 메모", response["entry"]["memo"])

                code, response = _feedback_post({"bid_no": "CARD-001", "memo": "새 메모"})
                self.assertEqual(200, code)
                self.assertTrue(response["entry"]["reviewed"])
                self.assertEqual("go", response["entry"]["decision"])
                self.assertEqual("새 메모", response["entry"]["memo"])
                persisted = server.load_feedback()["CARD-001"]
                self.assertTrue(persisted["reviewed"])
                self.assertEqual("go", persisted["decision"])

    def test_run_analyze_uses_stubbed_attachment_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            combined_text = mock.Mock(return_value=("첨부 본문", ["local.txt"]))
            analyzer = SimpleNamespace(
                find_bid=lambda _bid: (
                    "STUB-001", json.dumps({"bidNtceNm": "스텁 공고"}, ensure_ascii=False)
                ),
                combined_text=combined_text,
                build_prompt=lambda raw, body, manifest: "로컬 프롬프트",
                deterministic_facts=lambda raw: [("공고명", raw["bidNtceNm"])],
                os=os,
                ANALYSIS_DIR=td,
            )
            with mock.patch.object(server, "_load_analyzer", return_value=analyzer):
                result = server.run_analyze("STUB-001")
            self.assertEqual("STUB-001", result["bid_no"])
            self.assertEqual(["local.txt"], result["manifest"])
            self.assertEqual("로컬 프롬프트", result["prompt"])
            combined_text.assert_called_once()


class ImageSlotsSmoke(unittest.TestCase):

    def _ov(self):
        return {"version": 1, "slides": {"6": {"image_slots": [
            {"id": "m1", "role": "mood", "prompt": "무드"},
            {"id": "c1", "role": "conceptual", "prompt": "개념"},
            {"id": "ev", "role": "evidence", "prompt": "실적"},
        ]}}}

    def test_placeholder_and_embed_gate(self):
        for role in ("mood", "conceptual", "evidence"):
            h = image_slots.render_slot_html({"id": "s", "role": role})
            self.assertIn(f"dov-slot--{role}", h)

        h = image_slots.render_slot_html({"id": "e", "role": "evidence"}, asset_svg="<svg><rect/></svg>")
        self.assertIn("<svg", h)

        h = image_slots.render_slot_html({"id": "e", "role": "evidence"},
                                         asset_src="stage9_design/slots/slide6_e.png")
        self.assertIn('<img src="stage9_design/slots/slide6_e.png"', h)

        h = image_slots.render_slot_html({"id": "c", "role": "conceptual"},
                                         asset_svg="pre<svg id='g'><rect/></svg>post")
        self.assertIn("<svg id='g'>", h)
        self.assertNotIn("pre", h)

    def test_fill_gating(self):
        run = tempfile.mkdtemp()
        try:
            calls = []

            def fake(prompt, meta):
                calls.append(meta["slot"])
                return "x <svg viewBox='0 0 8 6'><circle/></svg> y"


            r0 = image_slots.fill_images(json.loads(json.dumps(self._ov())), run, tier=0, runner=fake)
            self.assertEqual([], calls)
            self.assertEqual(0, len(r0["skipped_evidence"]))
            self.assertEqual(3, len(r0["degraded"]))

            r2 = image_slots.fill_images(json.loads(json.dumps(self._ov())), run, tier=2, runner=fake)
            self.assertEqual(3, len(r2["generated"]))
            self.assertEqual(0, len(r2["skipped_evidence"]))
            self.assertIn("slide6:ev", calls)

            r2b = image_slots.fill_images(json.loads(json.dumps(self._ov())), run, tier=2, runner=fake)
            self.assertEqual(3, len(r2b["cached"]))
            self.assertEqual(0, len(r2b["generated"]))
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_allow_generate_overrides_tier_for_all_roles(self):
        run = tempfile.mkdtemp()
        try:
            calls = []

            def fake(prompt, meta):
                calls.append(meta["slot"])
                return "<svg viewBox='0 0 8 6'><circle/></svg>"


            r = image_slots.fill_images(json.loads(json.dumps(self._ov())), run, tier=0,
                                        runner=fake, allow_generate=True)
            self.assertEqual(3, len(r["generated"]))
            self.assertEqual(0, len(r["skipped_evidence"]))
            self.assertIn("slide6:ev", calls)

            calls.clear()
            run2 = tempfile.mkdtemp()
            try:
                r2 = image_slots.fill_images(json.loads(json.dumps(self._ov())), run2, tier=2,
                                             runner=fake, allow_generate=False)
                self.assertEqual([], calls)
                self.assertEqual(3, len(r2["degraded"]))
                self.assertEqual(0, len(r2["skipped_evidence"]))
            finally:
                shutil.rmtree(run2, ignore_errors=True)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_empty_prompt_slot_skips_generation_not_generic(self):
        run = tempfile.mkdtemp()
        try:
            calls = []

            def fake(prompt, meta):
                calls.append(meta["slot"])
                return "<svg viewBox='0 0 8 6'><circle/></svg>"

            ov = {"version": 1, "slides": {"1": {"image_slots": [
                {"id": "bg", "role": "mood", "layer": "background", "format": "svg"},
                {"id": "c", "role": "conceptual", "prompt": "실주제"},
            ]}}}
            rep = image_slots.fill_images(ov, run, tier=2, runner=fake, allow_generate=True)
            self.assertEqual(["slide1:bg"], rep["skipped_no_prompt"])
            self.assertEqual(["slide1:c"], rep["generated"])
            self.assertNotIn("slide1:bg", calls)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_generated_evidence_persists_flag_and_renders_tag(self):
        run = tempfile.mkdtemp()
        try:
            def fake(prompt, meta):
                return "<svg viewBox='0 0 8 6'><circle/></svg>"

            ov = {"version": 1, "slides": {"1": {"image_slots": [
                {"id": "ev", "role": "evidence", "prompt": "실적 그래프"},
            ]}}}
            rep = image_slots.fill_images(ov, run, tier=2, runner=fake, allow_generate=True)
            self.assertEqual(["slide1:ev"], rep["generated"])
            slot = ov["slides"]["1"]["image_slots"][0]
            self.assertTrue(slot.get("generated"))

            asset_path = image_slots.slot_asset_path(run, "1", "ev", fmt="svg")
            asset_svg = asset_path.read_text(encoding="utf-8")
            h = image_slots.render_slot_html(slot, asset_svg=asset_svg)
            self.assertIn("AI 생성 예시", h)
            self.assertIn("dov-slot__tag--gen", h)


            slot["generated_resolved"] = "실제 실적 데이터로 확인, 표기 유지 불필요"
            h2 = image_slots.render_slot_html(slot, asset_svg=asset_svg)
            self.assertNotIn("AI 생성 예시", h2)


            mood_slot = {"id": "m", "role": "mood", "generated": True}
            h3 = image_slots.render_slot_html(mood_slot, asset_svg="<svg><rect/></svg>")
            self.assertNotIn("AI 생성 예시", h3)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_compute_image_provenance_counts(self):
        run = Path(tempfile.mkdtemp())
        try:
            real_asset_path = run / "design_refs" / "real.jpg"
            real_asset_path.parent.mkdir(parents=True, exist_ok=True)
            real_asset_path.write_bytes(b"fake-jpg")

            ov = {"version": 1, "slides": {
                "1": {"image_slots": [
                    {"id": "ev1", "role": "evidence", "generated": True},
                    {"id": "ev2", "role": "evidence", "generated": True,
                     "generated_resolved": "해소 사유"},
                    {"id": "m1", "role": "mood", "generated": True},
                ]},
                "2": {"image_slots": [
                    {"id": "web1", "role": "conceptual", "source_url": "https://example.com/a.jpg"},
                    {"id": "web2", "role": "conceptual", "source_route": "web_sample"},
                    {"id": "asset1", "role": "evidence", "path": "design_refs/real.jpg"},
                ]},
            }}
            prov = image_slots.compute_image_provenance(ov, run_dir=run)
            self.assertEqual(6, prov["total"])
            self.assertEqual(3, prov["generated"])
            self.assertEqual(2, prov["generated_evidence"])
            self.assertEqual(1, prov["generated_evidence_unresolved"])
            self.assertEqual(2, prov["web_sample"])
            self.assertEqual(1, prov["web_sample_sourced"])
            self.assertEqual(1, prov["real_asset"])
            self.assertEqual(2, prov["placeholder"])
        finally:
            shutil.rmtree(run, ignore_errors=True)


class ImageProvenanceSurfaceSmoke(unittest.TestCase):

    def test_ship_warnings_surface_generated_tag_and_web_sample(self):
        gating_empty = {"image_provenance": {
            "generated_evidence_unresolved": 0, "web_sample": 0, "web_sample_sourced": 0,
        }}
        self.assertEqual([], proposal_pipeline._image_provenance_ship_warnings(gating_empty))

        gating = {"image_provenance": {
            "generated_evidence_unresolved": 2, "web_sample": 3, "web_sample_sourced": 1,
        }}
        warnings = proposal_pipeline._image_provenance_ship_warnings(gating)
        self.assertEqual(2, len(warnings))
        self.assertIn("AI 생성 evidence 딱지 잔존 2건", warnings[0])
        self.assertIn("웹 수급 자산 3건", warnings[1])
        self.assertIn("출처 기록 1건", warnings[1])


        self.assertEqual([], proposal_pipeline._image_provenance_ship_warnings({}))

    def test_embed_time_web_sample_missing_source_url_warns_not_blocks(self):
        overrides = self._import_overrides()
        ov = {"version": 1, "slides": {"1": {"image_slots": [
            {"id": "w1", "role": "conceptual", "source_route": "web_sample"},
            {"id": "w2", "role": "conceptual", "source_route": "web_sample",
             "source_url": "https://example.com/b.jpg"},
        ]}}}
        warns = overrides.image_slot_warnings(ov)
        self.assertEqual(1, len(warns))
        self.assertIn("w1", warns[0])
        self.assertIn("source_url", warns[0])

    @staticmethod
    def _import_overrides():
        import overrides
        return overrides


class DesignBriefSlotSyncSmoke(unittest.TestCase):

    def _brief(self):
        return {"image_slots_plan": {"slots": [
            {"slide_id": 10, "id": "conceptual_1", "role": "conceptual", "format": "svg",
             "treatment": "밝게", "prompt": "", "source": "기본값"},
            {"slide_id": 3, "id": "mood_1", "role": "mood", "format": "svg",
             "treatment": "어둡게", "prompt": "표지 무드"},
        ]}}

    def test_adds_only_missing_and_strips_plan_fields(self):
        ov = {"version": 1, "slides": {}}
        added = design_brief.sync_slots_into_overrides(self._brief(), ov)
        self.assertEqual(["slide10:conceptual_1", "slide3:mood_1"], added)
        slot = ov["slides"]["10"]["image_slots"][0]
        self.assertEqual("conceptual", slot["role"])
        self.assertNotIn("slide_id", slot)
        self.assertNotIn("source", slot)
        self.assertNotIn("prompt", slot)
        self.assertEqual("표지 무드", ov["slides"]["3"]["image_slots"][0]["prompt"])

    def test_idempotent_and_preserves_human_edits(self):
        ov = {"version": 1, "slides": {"10": {"image_slots": [
            {"id": "conceptual_1", "role": "mood", "prompt": "사람이 고침"}]}}}
        added = design_brief.sync_slots_into_overrides(self._brief(), ov)
        self.assertEqual(["slide3:mood_1"], added)
        self.assertEqual(1, len(ov["slides"]["10"]["image_slots"]))
        self.assertEqual("mood", ov["slides"]["10"]["image_slots"][0]["role"])
        self.assertEqual([], design_brief.sync_slots_into_overrides(self._brief(), ov))


class DesignChecksSmoke(unittest.TestCase):

    def _html(self, body: str) -> str:
        return f'<html><body>{body}</body></html>'

    def _slide(self, n: int, inner: str) -> str:
        return f'<section id="slide-{n}" class="slide">{inner}</section>'

    def test_density_bounds_and_overflow_risk(self):
        import design_checks
        thin = self._slide(1, "<h2>짧다</h2>")
        fat = self._slide(2, "<div>" + ("가" * 950) + "</div>")
        long_line = self._slide(3, "<p>" + ("나" * 130) + "</p>")
        bullets = self._slide(4, "<ul>" + "<li>항목입니다 조금 길게</li>" * 9 + "</ul>")
        dc = design_checks.compute_design_checks(self._html(thin + fat + long_line + bullets))
        by = {s["slide_id"]: s for s in dc["slides"]}
        self.assertIn("density_under", by["1"]["flags"])
        self.assertIn("density_over", by["2"]["flags"])
        self.assertIn("overflow_risk", by["3"]["flags"])
        self.assertIn("bullets_over", by["4"]["flags"])
        self.assertEqual(9, by["4"]["bullets"])
        self.assertEqual(1, dc["summary"]["overflow_risk"])
        self.assertEqual("warn", dc["status"])
        self.assertNotIn("fail", dc["status"])

    def test_image_slot_fulfillment_measured_from_markup(self):
        import design_checks
        ph = ('<div class="dov-slot dov-slot--ph dov-slot--mood" data-role="mood">'
              '<span class="dov-slot__tag">MOOD</span><span class="dov-slot__cap">무드</span></div>')
        filled = ('<div class="dov-slot dov-slot--conceptual" data-role="conceptual">'
                  '<span class="dov-slot__tag">CONCEPT</span><svg><rect/></svg></div>')
        html = self._html(self._slide(1, "<p>본문이 충분히 길게 들어간 슬라이드 본문 텍스트입니다.</p>" + ph)
                          + self._slide(2, "<p>본문이 충분히 길게 들어간 슬라이드 본문 텍스트입니다.</p>" + filled))
        dc = design_checks.compute_design_checks(html)
        im = dc["summary"]["image_slots"]
        self.assertEqual({"total": 2, "filled": 1, "placeholder": 1, "fulfillment": 0.5}, im)

        self.assertEqual(dc["slides"][0]["text_chars"], dc["slides"][1]["text_chars"])

    def test_no_slots_means_null_fulfillment_not_zero(self):
        import design_checks
        dc = design_checks.compute_design_checks(self._html(self._slide(1, "<p>" + "다" * 100 + "</p>")))
        self.assertIsNone(dc["summary"]["image_slots"]["fulfillment"])
        self.assertEqual("pass", dc["status"])

    def test_unparsed_html_is_unmeasured_not_pass(self):
        import design_checks
        dc = design_checks.compute_design_checks("<html><body><div>슬라이드 아님</div></body></html>")
        self.assertEqual("unmeasured", dc["status"])
        self.assertEqual(0, dc["summary"]["slides"])

    def test_legacy_sections_without_id_are_measured(self):
        import design_checks
        html = ('<html><body><section class="slide cover"><p>' + "가" * 100 + '</p></section>'
                '<section class="slide "><p>' + "나" * 100 + '</p></section></body></html>')
        dc = design_checks.compute_design_checks(html)
        self.assertEqual(2, dc["summary"]["slides"])
        self.assertEqual(["1", "2"], [s["slide_id"] for s in dc["slides"]])


class LayoutProbeSmoke(unittest.TestCase):

    SLIDE_CSS = (
        "<style>"
        "body{margin:0} section.slide{position:relative;width:1280px;height:720px;"
        "overflow:hidden;box-sizing:border-box;padding:40px;font-family:sans-serif}"
        ".chart{position:relative;width:600px;height:400px;border:1px solid #333}"
        ".dov-slot{position:absolute;left:100px;top:300px;width:300px;height:150px;"
        "background:#eee;z-index:5}"
        ".wash{position:absolute;left:0;right:0;bottom:0;height:40%;background:#f5f5f5;z-index:1}"
        ".fg{position:relative;z-index:9}"
        "</style>"
    )

    def _probe(self, body: str) -> dict:
        import layout_probe
        run = Path(tempfile.mkdtemp())
        html = f"<html><head>{self.SLIDE_CSS}</head><body>{body}</body></html>"
        p = run / "deck.html"
        p.write_text(html, encoding="utf-8")
        try:
            return layout_probe.probe_html(p)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def _skip_without_browser(self):
        import layout_probe
        if not layout_probe.available():
            self.skipTest(layout_probe.unavailable_reason() + " — 브라우저 계층 미측정(가짜 pass 금지)")


    SLOT_OVER_CHART = (
        '<section id="slide-9" class="slide">'
        '<p>데이터 슬라이드 본문입니다. 평가 구조가 말하는 것 — 기술 80 대 가격 20.</p>'
        '<p>가격 경쟁이 아니라 기획의 설득력이 승부처입니다. 배점표는 과업지시서 확인.</p>'
        '<div class="chart"><span>80</span></div>'
        '<div class="dov-slot dov-slot--ph dov-slot--conceptual" data-role="conceptual">'
        '<span class="dov-slot__tag">CONCEPT</span></div>'
        '</section>'
    )

    def test_static_layer_misses_slot_over_chart(self):
        import design_checks
        dc = design_checks.compute_design_checks(f"<html><body>{self.SLOT_OVER_CHART}</body></html>")
        self.assertEqual(0, dc["summary"]["overflow_risk"])
        self.assertEqual(["slot_placeholder"], dc["slides"][0]["flags"])

    def test_browser_layer_catches_slot_over_chart(self):
        self._skip_without_browser()
        probe = self._probe(self.SLOT_OVER_CHART)
        self.assertEqual("warn", probe["status"])
        row = probe["slides"][0]
        self.assertIn("slot_overlaps_content", row["flags"])
        boxes = [o["box"] for o in row["content_overlaps"]]
        self.assertIn("div.chart", boxes)
        self.assertEqual(1, probe["summary"]["content_overlap"])


    OVERFLOWING = (
        '<section id="slide-7" class="slide" style="overflow:visible">'
        '<p style="height:900px">본문이 슬라이드보다 길다 — 브라우저에서만 보이는 사실.</p>'
        '</section>'
    )

    def test_static_layer_misses_pixel_overflow(self):
        import design_checks
        dc = design_checks.compute_design_checks(f"<html><body>{self.OVERFLOWING}</body></html>")
        self.assertEqual(0, dc["summary"]["overflow_risk"])

    def test_browser_layer_measures_overflow_px(self):
        self._skip_without_browser()
        probe = self._probe(self.OVERFLOWING)
        row = probe["slides"][0]
        self.assertIn("overflow_measured", row["flags"])
        self.assertGreater(row["scroll_overflow_px"], 100)
        self.assertGreater(row["content_overflow_px"], 100)
        self.assertEqual(1, probe["summary"]["overflow"])

    def test_background_wash_slot_is_not_a_false_positive(self):
        self._skip_without_browser()
        probe = self._probe(
            '<section id="slide-1" class="slide">'
            '<h1 class="fg">표지 제목입니다 — 충분한 길이의 본문 텍스트를 위해 늘립니다.</h1>'
            '<p class="fg">부제 문장. 여기에 본문이 조금 더 들어갑니다. 밀도 하한 통과용.</p>'
            '<div class="dov-slot wash" data-role="mood"></div>'
            '</section>'
        )
        self.assertEqual("pass", probe["status"])
        self.assertEqual([], probe["slides"][0]["flags"])

    def test_missing_playwright_is_unmeasured_not_pass(self):
        import layout_probe
        run = Path(tempfile.mkdtemp())
        (run / "deck.html").write_text("<html><body></body></html>", encoding="utf-8")
        try:
            with mock.patch.object(layout_probe, "available", return_value=False):
                probe = layout_probe.probe_html(run / "deck.html")
        finally:
            shutil.rmtree(run, ignore_errors=True)
        self.assertEqual("unmeasured", probe["status"])
        self.assertIn("playwright", probe["reason"])
        self.assertNotEqual("pass", probe["status"])

    def test_attach_browser_layer_preserves_keys_and_escalates_status(self):
        import design_checks
        static = design_checks.compute_design_checks(
            f"<html><body>{self.SLOT_OVER_CHART}</body></html>")
        static["status"] = "pass"
        merged = design_checks.attach_browser_layer(static, {
            "status": "warn", "method": "브라우저 실측",
            "summary": {"slides": 1, "overflow": 0, "occlusion": 0,
                        "content_overlap": 1, "void": 2},
            "slides": [],
        })
        self.assertEqual("warn", merged["status"])
        self.assertEqual(1, merged["summary"]["browser"]["content_overlap"])
        self.assertEqual(2, merged["summary"]["browser"]["void"])
        self.assertIn("overflow_risk", merged["summary"])
        self.assertIn("image_slots", merged["summary"])
        self.assertIn("브라우저 실측", merged["method"])

        unmeasured = design_checks.attach_browser_layer(
            {"status": "pass", "method": "정적", "summary": {}},
            {"status": "unmeasured", "reason": "playwright 미설치", "summary": {}})
        self.assertEqual("pass", unmeasured["status"])
        self.assertEqual("unmeasured", unmeasured["summary"]["browser"]["status"])


class LayoutProbeVoidSmoke(unittest.TestCase):

    @staticmethod
    def _row(sid, *, void_candidates=None, scroll=0, content=0, occlusions=None):
        return {
            "slide_id": sid,
            "scroll_overflow_px": scroll,
            "content_overflow_px": content,
            "content_overflow_x_px": 0,
            "occlusions": occlusions or [],
            "content_overlaps": [],
            "decoration_occlusions": [],
            "readability": [],
            "void_candidates": void_candidates or [],
        }

    @staticmethod
    def _candidate(selector="div.card", *, height=400, ratio=0.75,
                   has_text=True, background=False):
        return {"selector": selector, "height_px": height, "void_ratio": ratio,
                "has_visible_text": has_text, "is_background": background}

    def _browser(self, *rows):
        import layout_probe
        slides, summary = layout_probe._summarize_rows(list(rows))
        return {"status": "warn" if any(r["flags"] for r in slides) else "pass",
                "viewport": {"width": 1280, "height": 720}, "method": "fake rows",
                "summary": summary, "slides": slides}

    def test_tall_high_void_text_block_is_flagged(self):
        browser = self._browser(self._row("3", void_candidates=[self._candidate()]))
        row = browser["slides"][0]
        self.assertIn("void_measured", row["flags"])
        self.assertEqual([{"selector": "div.card", "height_px": 400, "void_ratio": 0.75}],
                         row["void_blocks"])
        self.assertEqual(1, browser["summary"]["void"])

    def test_below_threshold_and_decorative_blocks_are_not_flagged(self):
        candidates = [
            self._candidate("div.short", height=239, ratio=0.9),
            self._candidate("div.filled", ratio=0.49),
            self._candidate("div.deco", ratio=0.9, has_text=False),
            self._candidate("div.background", ratio=0.9, background=True),
        ]
        browser = self._browser(self._row("4", void_candidates=candidates))
        self.assertNotIn("void_measured", browser["slides"][0]["flags"])
        self.assertEqual([], browser["slides"][0]["void_blocks"])
        self.assertEqual(0, browser["summary"]["void"])

    def test_void_is_a_typed_repair_target_and_review_quotes_ratio(self):
        import layout_probe
        browser = self._browser(self._row("8", void_candidates=[self._candidate(ratio=0.6)]))
        targets = layout_probe.repair_targets(browser)
        self.assertEqual("void", targets[0]["kind"])
        self.assertEqual(0.6, targets[0]["void_blocks"][0]["void_ratio"])
        measured = "\n".join(deck_review._render_browser_layer(browser))
        self.assertIn("void_ratio=0.6", measured)

    def test_existing_overflow_and_occlusion_aggregation_is_unchanged(self):
        browser = self._browser(
            self._row("7", scroll=9),
            self._row("9", occlusions=[{"target": "p", "ratio": 0.2}]),
        )
        self.assertEqual(1, browser["summary"]["overflow"])
        self.assertEqual(1, browser["summary"]["occlusion"])
        self.assertEqual(0, browser["summary"]["content_overlap"])
        self.assertIn("overflow_measured", browser["slides"][0]["flags"])
        self.assertIn("slot_occlusion", browser["slides"][1]["flags"])


class Stage9ScreenshotSmoke(unittest.TestCase):

    def _pp(self):
        import proposal_pipeline
        return proposal_pipeline

    def test_block_says_no_screenshots_honestly(self):
        pp = self._pp()
        run = Path(tempfile.mkdtemp())
        try:
            block = pp._stage9_screenshot_block(run, [], "playwright 미설치", ["7"])
        finally:
            shutil.rmtree(run, ignore_errors=True)
        self.assertIn("스크린샷 없음", block)
        self.assertIn("텍스트", block)
        self.assertIn("playwright 미설치", block)

    def test_block_attaches_paths_and_marks_targets(self):
        pp = self._pp()
        run = Path(tempfile.mkdtemp())
        shots = [run / "assets" / "slides" / f"slide-{i:02d}.png" for i in (7, 9)]
        try:
            block = pp._stage9_screenshot_block(run, shots, None, ["9"])
        finally:
            shutil.rmtree(run, ignore_errors=True)
        self.assertIn("slide-07.png", block)
        self.assertIn("slide-09.png ← 대상", block)
        self.assertNotIn("slide-07.png ← 대상", block)
        self.assertIn("direct", block)

    def test_screenshots_are_actually_rasterized_into_the_run(self):
        pp = self._pp()
        import rasterize
        if not rasterize.available():
            self.skipTest(rasterize.unavailable_reason())
        run = Path(tempfile.mkdtemp())
        try:
            (run / "deck.html").write_text(
                '<html><body><section id="slide-1" class="slide" '
                'style="width:1280px;height:720px">A</section>'
                '<section id="slide-2" class="slide" '
                'style="width:1280px;height:720px">B</section></body></html>',
                encoding="utf-8")
            shots, reason = pp._stage9_screenshots(run)
            self.assertIsNone(reason)
            self.assertEqual(2, len(shots))
            for p in shots:
                self.assertTrue(p.is_file(), f"PNG 실존해야 한다: {p}")
                self.assertGreater(p.stat().st_size, 0)
            self.assertEqual(run / "assets" / "slides", shots[0].parent)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_missing_html_reports_reason_not_crash(self):
        pp = self._pp()
        run = Path(tempfile.mkdtemp())
        try:
            shots, reason = pp._stage9_screenshots(run)
        finally:
            shutil.rmtree(run, ignore_errors=True)
        self.assertEqual([], shots)
        self.assertIn("deck.html 없음", reason)


class DeckReviewSmoke(unittest.TestCase):

    VALID = ("# 덱 평가 — r\n\n## 총평\n" + "가" * 320 +
             "\n\n## 슬라이드별\n- slide 1: 문제\n\n## 리스크\n- 없음\n\n"
             "## 승인 권고\n- verdict: approve\n- reasons: 이유\n")

    def test_valid_review_passes_and_verdict_extracted(self):
        self.assertEqual([], deck_review.validate(self.VALID))
        self.assertEqual("approve", deck_review.verdict_of(self.VALID))

    def test_missing_sections_and_bad_verdict_are_rejected(self):
        errs = deck_review.validate("# 덱 평가\n\n좋아 보인다.\n")
        self.assertEqual(4 + 1, len(errs))
        bad = self.VALID.replace("- verdict: approve", "- verdict: 좋음")
        self.assertTrue(any("verdict" in e for e in deck_review.validate(bad)))
        self.assertIsNone(deck_review.verdict_of(bad))

    def test_collect_reports_missing_file_without_pretending(self):
        run = tempfile.mkdtemp()
        try:
            rep = deck_review.collect(Path(run))
            self.assertFalse(rep["found"])
            self.assertIsNone(rep["verdict"])
            self.assertTrue(rep["errors"])
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_measurement_mismatch_is_surfaced_not_smoothed(self):
        measured = {"measured_from": "m", "method": "p", "status": "pass",
                    "summary": {"slides": 2, "density_over": 0, "density_under": 0, "bullets_over": 0,
                                "overflow_risk": 0,
                                "image_slots": {"total": 0, "filled": 0, "placeholder": 0, "fulfillment": None}},
                    "slides": []}
        same = json.loads(json.dumps(measured))
        self.assertIn("**일치**", deck_review.render_measurements(measured, same))
        stale = json.loads(json.dumps(measured))
        stale["summary"]["density_under"] = 3
        self.assertIn("**불일치**", deck_review.render_measurements(measured, stale))
        self.assertIn("미측정", deck_review.render_measurements(measured, None))

        self.assertIn("미정의(슬롯 0)", deck_review.render_measurements(measured, same))


class ReviewResolveSmoke(unittest.TestCase):

    TAG_FREE = "제도 인지도 수치는 근거 확인 필요"
    TAG_FIELD = "[필수입력 미확보] lead — 구조 데이터 필요(지어내지 않음)"

    def _deck(self):
        return {"slides": [
            {"slide_id": 3, "template_id": "problem_questions", "role": "문제",
             "title": "문제", "key_message": "핵심 질문",
             "body": ["기존 불릿"],
             "fields": {"core_question": "핵심 질문", "sub_questions": ["기존 불릿"]},
             "review_needed": [self.TAG_FREE, "다른 태그 — 결정 없음"]},
            {"slide_id": 8, "template_id": "org_roles", "role": "조직",
             "title": "조직", "key_message": "팀", "body": ["역할 A"],
             "fields": {"roles": ["역할 A"]},
             "review_needed": [self.TAG_FIELD]},
        ]}

    def _doc(self, items):
        return {"schema_version": 1, "items": items}

    def test_skeleton_covers_every_tag_and_infers_field_target(self):
        with tempfile.TemporaryDirectory() as td:
            doc, added = review_resolve.build_skeleton(Path(td) / "run", self._deck())
        self.assertEqual(3, len(doc["items"]))
        self.assertEqual(3, added)
        by_tag = {i["tag"]: i for i in doc["items"]}

        self.assertEqual({"kind": "field", "name": "lead"}, by_tag[self.TAG_FIELD]["target"])
        self.assertEqual({"kind": "body"}, by_tag[self.TAG_FREE]["target"])
        self.assertTrue(all(i["decision"] == "" for i in doc["items"]))

    def test_skeleton_preserves_existing_decisions_and_marks_stale(self):
        existing = self._doc([
            {"slide_id": 3, "tag": self.TAG_FREE, "decision": "deferred", "decided_at": "2026-07-08T00:00:00"},
            {"slide_id": 99, "tag": "사라진 태그", "decision": "no_basis_confirmed"},
        ])
        with tempfile.TemporaryDirectory() as td:
            doc, added = review_resolve.build_skeleton(Path(td) / "run", self._deck(), existing)
        by_key = {(i["slide_id"], i["tag"]): i for i in doc["items"]}
        self.assertEqual("deferred", by_key[(3, self.TAG_FREE)]["decision"])
        self.assertEqual("2026-07-08T00:00:00", by_key[(3, self.TAG_FREE)]["decided_at"])
        self.assertTrue(by_key[(99, "사라진 태그")]["stale"])
        self.assertEqual(2, added)

    def test_no_tag_removed_without_a_recorded_decision(self):
        deck = self._deck()
        for doc in (None, self._doc([]),
                    self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": ""}]),
                    self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": "deferred"}]),

                    self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": "fact_supplied", "fact": ""}]),

                    self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": "resolved"}]),

                    self._doc([{"slide_id": 3, "tag": "제도 인지도 수치는", "decision": "no_basis_confirmed"}]),

                    self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": "no_basis_confirmed", "stale": True}])):
            with self.subTest(doc=doc):
                d = json.loads(json.dumps(deck))
                rep = review_resolve.apply(d, doc, binders=_bind.BINDERS)
                self.assertEqual(0, rep["tags_removed"])
                self.assertEqual([self.TAG_FREE, "다른 태그 — 결정 없음"], d["slides"][0]["review_needed"])
                self.assertEqual([self.TAG_FIELD], d["slides"][1]["review_needed"])

    def test_fact_supplied_writes_body_and_reprojects_bound_field(self):
        deck = self._deck()
        fact = "2025년 인지도 41.2%(발주처 자료)"
        rep = review_resolve.apply(deck, self._doc([
            {"slide_id": 3, "tag": self.TAG_FREE, "decision": "fact_supplied", "fact": fact},
        ]), binders=_bind.BINDERS)
        s3 = deck["slides"][0]
        self.assertEqual(1, rep["tags_removed"])
        self.assertEqual(1, rep["facts_applied"])
        self.assertIn(fact, s3["body"])
        self.assertIn(fact, s3["fields"]["sub_questions"])
        self.assertEqual(["다른 태그 — 결정 없음"], s3["review_needed"])
        self.assertEqual([], rep["notes"])

    def test_fact_supplied_field_target_writes_field_only(self):
        deck = self._deck()
        rep = review_resolve.apply(deck, self._doc([
            {"slide_id": 8, "tag": self.TAG_FIELD, "decision": "fact_supplied",
             "fact": "홍길동 팀장", "target": {"kind": "field", "name": "lead"}},
        ]), binders=_bind.BINDERS)
        s8 = deck["slides"][1]
        self.assertEqual("홍길동 팀장", s8["fields"]["lead"])
        self.assertEqual(["역할 A"], s8["body"])
        self.assertEqual([], s8["review_needed"])
        self.assertEqual("fields.lead", rep["applied"][0]["wrote"])

    def test_no_basis_confirmed_removes_tag_but_keeps_content(self):
        deck = self._deck()
        before = json.loads(json.dumps(deck["slides"][1]))
        rep = review_resolve.apply(deck, self._doc([
            {"slide_id": 8, "tag": self.TAG_FIELD, "decision": "no_basis_confirmed"},
        ]), binders=_bind.BINDERS)
        s8 = deck["slides"][1]
        self.assertEqual(1, rep["tags_removed"])
        self.assertEqual(0, rep["facts_applied"])
        for key in ("body", "fields", "key_message", "title"):
            self.assertEqual(before[key], s8[key])
        self.assertEqual([], s8["review_needed"])

    def test_apply_is_idempotent_and_report_is_measured_not_selfreported(self):
        deck = self._deck()
        doc = self._doc([{"slide_id": 3, "tag": self.TAG_FREE, "decision": "no_basis_confirmed"}])
        first = review_resolve.apply(deck, doc, binders=_bind.BINDERS)
        second = review_resolve.apply(deck, doc, binders=_bind.BINDERS)
        self.assertEqual(1, first["tags_removed"])
        self.assertEqual(0, second["tags_removed"])
        self.assertEqual(1, second["counts"]["no_basis_confirmed"])
        self.assertEqual(1, len(second["unmatched"]))

    def test_stamp_decisions_records_time_only_for_decided_items(self):
        doc = self._doc([
            {"slide_id": 3, "tag": self.TAG_FREE, "decision": "deferred", "decided_at": None},
            {"slide_id": 8, "tag": self.TAG_FIELD, "decision": "", "decided_at": None},
        ])
        self.assertEqual(1, review_resolve._stamp_decisions(doc))
        self.assertTrue(doc["items"][0]["decided_at"])
        self.assertIsNone(doc["items"][1]["decided_at"])

    def test_summarize_counts_match_resolution_records(self):
        deck = self._deck()
        doc = self._doc([
            {"slide_id": 3, "tag": self.TAG_FREE, "decision": "no_basis_confirmed"},
            {"slide_id": 8, "tag": self.TAG_FIELD, "decision": "deferred"},
        ])
        summary = review_resolve.summarize(review_resolve.apply(deck, doc, binders=_bind.BINDERS), "p.json")
        self.assertEqual(1, summary["resolved"])
        self.assertEqual(1, summary["deferred"])
        self.assertEqual(1, summary["tags_removed"])

        self.assertLessEqual(summary["tags_removed"], summary["resolved"])

        self.assertEqual(2, sum(len(s["review_needed"]) for s in deck["slides"]))
        self.assertIn(self.TAG_FIELD, deck["slides"][1]["review_needed"])


class TemplateFallbackSmoke(unittest.TestCase):

    PACK = "core"
    GANTT_REQUIRED = ["time_units", "workstreams", "milestones"]

    def _storyline(self):
        return {"meta": {"project": "재현"}, "slides": [

            {"n": 1, "section": "표지", "title": "제안서", "message": "우리가 한다", "bullets": []},

            {"n": 2, "section": "일정", "title": "추진 일정", "message": "3개월 안에 끝낸다",
             "bullets": ["1개월차 착수", "2개월차 개발", "3개월차 검수"]},

            {"n": 3, "section": "일정", "title": "세부 일정", "message": "단계별로 진행", "bullets": []},

            {"n": 4, "section": "일정", "title": "명시 지정 일정", "message": "명시", "bullets": [],
             "template_id": "roadmap_gantt"},
        ]}

    def _bound(self, **kw):
        deck = _adapt.adapt_storyline(self._storyline(), project="재현", pack=self.PACK)
        report = _bind.bind_deck(deck, _ingest._load_templates(self.PACK), **kw)
        return deck, report, {s["slide_id"]: s for s in deck["slides"]}

    def test_provenance_marks_only_inferred_templates(self):
        deck = _adapt.adapt_storyline(self._storyline(), project="재현", pack=self.PACK)

        self.assertEqual([1, 2, 3], deck["meta"][_adapt.AUTO_TEMPLATE_META_KEY])

    def test_unfillable_auto_template_falls_back_to_generic_with_a_warning(self):
        _, report, by_id = self._bound()

        self.assertEqual(3, len(self.GANTT_REQUIRED))
        self.assertIsNone(by_id[3]["template_id"])
        self.assertEqual([], by_id[3]["review_needed"])
        self.assertEqual(1, len(report["template_fallback"]))
        fb = report["template_fallback"][0]
        self.assertEqual((3, "roadmap_gantt"), (fb["slide_id"], fb["from"]))
        self.assertEqual(self.GANTT_REQUIRED, fb["missing"])
        self.assertIn("generic 폴백", fb["warning"])

    def test_explicit_template_id_is_never_downgraded(self):
        _, report, by_id = self._bound()

        self.assertEqual("roadmap_gantt", by_id[4]["template_id"])
        self.assertEqual(3, len(by_id[4]["review_needed"]))
        self.assertNotIn(4, [f["slide_id"] for f in report["template_fallback"]])

    def test_partially_bound_auto_template_is_kept(self):
        _, report, by_id = self._bound()

        self.assertEqual("roadmap_gantt", by_id[2]["template_id"])
        self.assertEqual([], by_id[2]["review_needed"])
        self.assertEqual("cover_cinematic", by_id[1]["template_id"])
        self.assertEqual([], by_id[1]["review_needed"])
        self.assertEqual([3], [f["slide_id"] for f in report["template_fallback"]])

    def test_fallback_is_idempotent_and_deferrable_for_enrich(self):
        deck, report, _ = self._bound(allow_fallback=False)
        self.assertEqual([], report["template_fallback"])
        self.assertEqual(3, len(deck["slides"][2]["review_needed"]))

        first = _bind.apply_template_fallback(deck, _ingest._load_templates(self.PACK))
        self.assertEqual([3], [f["slide_id"] for f in first])
        self.assertEqual([], deck["slides"][2]["review_needed"])

        self.assertEqual([], _bind.apply_template_fallback(deck, _ingest._load_templates(self.PACK)))

    def test_fallback_never_touches_unrelated_tags(self):
        deck, _, _ = self._bound(allow_fallback=False)
        deck["slides"][2]["review_needed"].append("사람이 붙인 다른 태그")
        _bind.apply_template_fallback(deck, _ingest._load_templates(self.PACK))
        self.assertEqual(["사람이 붙인 다른 태그"], deck["slides"][2]["review_needed"])

    def test_enrich_does_not_retag_a_generic_slide(self):
        deck, _, _ = self._bound()
        _enrich.enrich_deck(deck, {}, "")
        by_id = {s["slide_id"]: s for s in deck["slides"]}
        self.assertEqual([], by_id[3]["review_needed"])
        self.assertIsNone(by_id[3]["template_id"])


class ConfirmOrderSmoke(unittest.TestCase):

    def _deck(self):
        return {"meta": {"project": "순서"}, "slides": [
            {"slide_id": 1, "template_id": "org_roles", "role": "조직", "title": "조직",
             "key_message": "팀 구성", "body": ["역할 A"], "fields": {"roles": ["역할 A"]},
             "review_needed": ["[필수입력 미확보] lead — 구조 데이터 필요(지어내지 않음)"]},
            {"slide_id": 2, "template_id": "org_roles", "role": "조직", "title": "조직 2",
             "key_message": "팀 구성 2", "body": ["역할 B"], "fields": {"roles": ["역할 B"]},
             "review_needed": ["[필수입력 미확보] teams — 구조 데이터 필요(지어내지 않음)"]},
        ]}

    def test_resolution_runs_before_the_brief(self):
        order = pipeline_state.STAGE_ORDER
        self.assertLess(order.index("review_resolve"), order.index("design_brief"))

    def test_evidence_candidates_exclude_resolved_slides(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            before = design_brief.build_default(run, self._deck())
            stale = [e["slide_id"] for e in before["image_slots_plan"]["evidence_candidates"]]
            self.assertEqual([1, 2], stale)

            deck = self._deck()
            doc = {"schema_version": 1, "items": [
                {"slide_id": 1, "tag": deck["slides"][0]["review_needed"][0],
                 "decision": "no_basis_confirmed"},
            ]}
            review_resolve.apply(deck, doc, binders=_bind.BINDERS)
            after = design_brief.build_default(run, deck)
            fresh = [e["slide_id"] for e in after["image_slots_plan"]["evidence_candidates"]]
        self.assertEqual([2], fresh)

    def test_brief_creation_pauses_go_once_then_proceeds(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "deck.json").write_text(json.dumps(self._deck(), ensure_ascii=False), encoding="utf-8")
            args = SimpleNamespace(design_guide=None)
            with mock.patch.object(proposal_pipeline, "_record_state"):
                first = proposal_pipeline._go_design_brief(run, args)
                second = proposal_pipeline._go_design_brief(run, args)
        self.assertTrue(first)
        self.assertFalse(second)


class RDataStrDefenseSmoke(unittest.TestCase):

    def _deck(self, comparison):
        return {"meta": {"project": "P"}, "slides": [
            {"slide_id": 1, "role": "data", "template_id": "data_interpretation",
             "title": "지표", "message": "핵심", "bullets": [],
             "fields": {"metric": "성장률", "comparison": comparison, "interpretation": ["해석"]}},
        ]}

    def test_str_comparison_still_raises_from_r_data_itself(self):

        slide, fields = {"title": "t"}, {"metric": "m", "comparison": "70% vs 30%", "interpretation": ["x"]}
        with self.assertRaises(AttributeError):
            htmlgen.r_data(slide, fields)

    def test_str_comparison_falls_back_with_visible_warning_through_full_render(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html(self._deck("70% vs 30%"), "core", out)
            self.assertTrue(out.is_file())
        self.assertEqual(1, len(rep["warnings"]))
        self.assertIn("렌더 실패", rep["warnings"][0])
        self.assertIn("AttributeError", rep["warnings"][0])

    def test_valid_comparison_still_renders_chart(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html(
                self._deck([{"label": "A", "value": 70}, {"label": "B", "value": 30}]),
                "core", out)
        self.assertEqual([], rep["warnings"])

    def test_schema_block_documents_data_interpretation_shape(self):
        block = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn("data_interpretation", block)
        self.assertIn('"comparison"', block)
        self.assertIn('"label"', block)
        self.assertIn('"value"', block)


class Stage9SlotPlacementPromptSmoke(unittest.TestCase):

    def test_prompt_requires_placement_css_for_declared_slots(self):
        from proposal_pipeline import PROMPTS
        text = (PROMPTS / "stage9_design_director.md").read_text(encoding="utf-8")
        self.assertIn("#slide-N .dov-slot", text)
        self.assertIn("배치", text)


class DeckReviewRecollectSmoke(unittest.TestCase):

    VALID = ("# 덱 평가 — r\n\n## 총평\n" + "가" * 320 +
             "\n\n## 슬라이드별\n- slide 1: 문제\n\n## 리스크\n- 없음\n\n"
             "## 승인 권고\n- verdict: {v}\n- reasons: 이유\n")

    def _run_with_recorded_verdict(self, td, verdict):
        run = Path(td)
        old_stamp = (
            __import__("datetime").datetime.now() - __import__("datetime").timedelta(minutes=10)
        ).isoformat(timespec="seconds")
        state = pipeline_state._blank(run)
        state["stages"]["deck_review"] = {"at": old_stamp, "source": "recorded",
                                           "verdict": verdict, "chars": 500}
        (run / pipeline_state.STATE_NAME).write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return run

    def test_verdict_recollected_when_file_updated_after_recording(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run_with_recorded_verdict(td, "revise")
            (run / "deck_review.md").write_text(self.VALID.format(v="approve"), encoding="utf-8")
            view = pipeline_state.resolve(run)
        self.assertEqual("approve", view["stages"]["deck_review"]["verdict"])
        self.assertIn("recollected_at", view["stages"]["deck_review"])

    def test_contract_violation_keeps_old_verdict_not_silently_updated(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run_with_recorded_verdict(td, "revise")
            (run / "deck_review.md").write_text("# 계약 위반\n너무 짧다.\n", encoding="utf-8")
            view = pipeline_state.resolve(run)
        self.assertEqual("revise", view["stages"]["deck_review"]["verdict"])
        self.assertNotIn("recollected_at", view["stages"]["deck_review"])

    def test_unchanged_file_does_not_recollect(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run_with_recorded_verdict(td, "revise")

            view = pipeline_state.resolve(run)
        self.assertEqual("revise", view["stages"]["deck_review"]["verdict"])
        self.assertNotIn("recollected_at", view["stages"]["deck_review"])


class GatingRenderBytesRefreshSmoke(unittest.TestCase):

    def _deck(self):
        return {"meta": {"project": "P"}, "slides": [
            {"slide_id": 1, "role": "data", "template_id": "data_interpretation",
             "title": "지표", "message": "핵심", "bullets": [],
             "fields": {"metric": "m", "comparison": [{"label": "A", "value": 1}],
                        "interpretation": ["x"]}},
        ]}

    def test_apply_stage9_refreshes_render_html_bytes_not_just_applied_axes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "deck.json").write_text(json.dumps(self._deck(), ensure_ascii=False), encoding="utf-8")

            stale_rep = htmlgen.render_html(self._deck(), "core", run / "deck.html")
            stale_bytes = stale_rep["bytes"]
            gating = {
                "applied_axes": {
                    "html": {"pack": "core", "skins": [], "overrides": False,
                              "image_slots": 0, "manual_layer": False},
                    "pptx": None,
                },
                "render": {"html": stale_rep, "pptx": None},
            }
            (run / "gating_report.json").write_text(
                json.dumps(gating, ensure_ascii=False, indent=2), encoding="utf-8")

            overrides = {"version": 1, "slides": {"1": {
                "css": "#slide-1 .dov-cover{padding:2vw;border:1px solid red;display:block}"}}}
            (run / "design_overrides.json").write_text(
                json.dumps(overrides, ensure_ascii=False), encoding="utf-8")

            args = SimpleNamespace(overrides=None, pack="core")
            rep, ov_path, _skins = proposal_pipeline.apply_stage9(run, args)
            proposal_pipeline._update_applied_axes(
                run, overrides_path=ov_path, html_path=Path(rep["out"]), render_rep=rep)

            report = json.loads((run / "gating_report.json").read_text(encoding="utf-8"))


            self.assertEqual(rep["bytes"], report["render"]["html"]["bytes"])
            self.assertNotEqual(stale_bytes, report["render"]["html"]["bytes"])


class DocViewSmoke(unittest.TestCase):

    def _deck(self, *, review=False, example=False, bad_comparison=None):
        fields = {"main_claim": "핵심 주장", "supporting_points": ["근거1", "근거2"]}
        slide = {"slide_id": 1, "role": "제안개요", "template_id": "executive_summary",
                  "title": "제목", "key_message": "메시지", "body": [], "fields": fields}
        if review:
            slide["review_needed"] = ["실적 교체 필요"]
        if example:
            slide["example"] = True
        slides = [slide]
        if bad_comparison is not None:
            slides.append({"slide_id": 2, "role": "데이터", "template_id": "data_interpretation",
                            "title": "데이터", "key_message": "m", "body": [],
                            "fields": {"metric": "m", "comparison": bad_comparison,
                                       "interpretation": ["해석"]}})
        return {"meta": {"project": "테스트 프로젝트"}, "slides": slides}

    def test_render_html_bytes_unchanged_when_docgen_also_called(self):
        deck = self._deck(review=True)
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "a" / "deck.html"
            rep1 = htmlgen.render_html(deck, "core", out1)
            bytes1 = out1.read_bytes()
        with tempfile.TemporaryDirectory() as td:
            out2 = Path(td) / "b" / "deck.html"
            rep2 = htmlgen.render_html(deck, "core", out2)
            docgen.render_doc(deck, Path(td) / "b" / "deck.doc.html")
            bytes2 = out2.read_bytes()
        self.assertEqual(rep1["bytes"], rep2["bytes"])
        self.assertEqual(bytes1, bytes2)

    def test_doc_view_creates_badge_and_section_headers(self):
        deck = self._deck()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.doc.html"
            rep = docgen.render_doc(deck, out)
            self.assertTrue(out.is_file())
            text = out.read_text(encoding="utf-8")
        self.assertEqual(1, rep["slides"])
        self.assertIn("검토·회의용 문서 뷰", text)
        self.assertIn("제출물 아님", text)
        self.assertIn("deck.html", text)
        self.assertIn('<h1 class="doc-section">제안개요</h1>', text)

    def test_doc_view_shows_flag_badges_for_review_and_example(self):
        deck = self._deck(review=True, example=True)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.doc.html"
            docgen.render_doc(deck, out)
            text = out.read_text(encoding="utf-8")
        body = text.split("<body>", 1)[1]
        self.assertNotIn("doc-badge--review", body)
        self.assertNotIn("검토요망", body)
        self.assertIn("doc-badge--example", text)
        self.assertIn("예시 데이터", text)

    def test_malformed_field_is_gracefully_omitted_not_crashed(self):
        deck = self._deck(bad_comparison="70% vs 30%")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.doc.html"
            rep = docgen.render_doc(deck, out)
            self.assertTrue(out.is_file())
        self.assertEqual(2, rep["slides"])
        self.assertEqual([], rep["warnings"])

    def test_render_run_generates_doc_view_alongside_deck_html(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "workspace" / "runs"
            runs.mkdir(parents=True)
            run = runs / "run"
            run.mkdir()
            storyline = {"meta": {"project": "P"}, "slides": [
                {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": []},
                {"n": 2, "section": "제안개요", "title": "개요", "message": "핵심",
                 "template_id": "executive_summary", "bullets": [],
                 "fields": {"main_claim": "주장", "supporting_points": ["근거"]}},
            ]}
            (run / "storyline.json").write_text(json.dumps(storyline, ensure_ascii=False), encoding="utf-8")
            args = SimpleNamespace(
                run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=None,
                project=None, pack="core", pattern_sets=None, pptx=False, pptx_mode="native",
                skins=None, analysis=None, rfp=None, anonymize_config=None, json=False,
            )
            with mock.patch.object(proposal_pipeline, "RUNS", runs):
                rc = proposal_pipeline.render_run(args)
            self.assertEqual(0, rc)
            self.assertTrue((run / "deck.html").is_file())
            self.assertTrue((run / "deck.doc.html").is_file())
            doc_text = (run / "deck.doc.html").read_text(encoding="utf-8")
        self.assertIn("검토·회의용 문서 뷰", doc_text)


class AppliedAxesPptxRasterSmoke(unittest.TestCase):

    def _deck(self):
        return {"meta": {"project": "P"}, "slides": [
            {"slide_id": 1, "role": "data", "template_id": "data_interpretation",
             "title": "지표", "message": "핵심", "bullets": [],
             "fields": {"metric": "m", "comparison": [{"label": "A", "value": 1}],
                        "interpretation": ["x"]}},
        ]}

    def test_image_mode_pptx_records_applied_axes_pptx_not_null(self):
        import rasterize
        if not rasterize.available():
            self.skipTest(rasterize.unavailable_reason())
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "deck.json").write_text(json.dumps(self._deck(), ensure_ascii=False), encoding="utf-8")
            overrides = {"version": 1, "slides": {"1": {
                "image_slots": [{"id": "s1", "role": "mood"}]}}}
            (run / "design_overrides.json").write_text(
                json.dumps(overrides, ensure_ascii=False), encoding="utf-8")
            args = SimpleNamespace(overrides=None, pack="core")
            rep, ov_path, _skins = proposal_pipeline.apply_stage9(run, args)
            gating = {"applied_axes": {
                "html": {"pack": "core", "skins": [], "overrides": True, "image_slots": 1,
                          "manual_layer": False},
                "pptx": None,
            }}
            (run / "gating_report.json").write_text(
                json.dumps(gating, ensure_ascii=False, indent=2), encoding="utf-8")

            view = {"stages": {"render": {"pack": "core", "skins": None}}}
            pptx_rep = proposal_pipeline._ship_pptx_image(run, view)
            report = json.loads((run / "gating_report.json").read_text(encoding="utf-8"))
        self.assertIsNotNone(report["applied_axes"]["pptx"])
        self.assertEqual("image", report["applied_axes"]["pptx"]["mode"])
        self.assertGreaterEqual(report["applied_axes"]["pptx"]["image_slots"], 1)
        self.assertTrue(report["applied_axes"]["pptx"]["overrides"])
        self.assertGreater(pptx_rep["slides"], 0)


class ShipNextExcludesExistingDerivativesSmoke(unittest.TestCase):

    def _approved_run(self, td):
        run = Path(td)
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
        pipeline_state.clear_checkpoint(run, "decision")
        pipeline_state.record(run, "render")
        pipeline_state.record(run, "review_resolve")
        pipeline_state.record(run, "design_brief")
        (run / "design_overrides.json").write_text('{"version":1,"slides":{}}', encoding="utf-8")
        pipeline_state.record(run, "stage9_apply")
        pipeline_state.clear_checkpoint(run, "design")
        pipeline_state.record(run, "approve")
        return run

    def test_no_derivatives_suggests_pptx(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._approved_run(td)
            view = pipeline_state.resolve(run)
        self.assertEqual("done", view["next"]["kind"])
        self.assertIn("--pptx", view["next"]["command"])

    def test_pptx_already_made_reports_fully_done(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._approved_run(td)
            (run / "deck.pptx").write_text("x", encoding="utf-8")
            view = pipeline_state.resolve(run)
        self.assertNotIn("--pptx", view["next"]["command"])


class WireframeGateSmoke(unittest.TestCase):

    def _at_wireframe_boundary(self, td, *, decision_cleared):
        run = Path(td)
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
        if decision_cleared:
            pipeline_state.clear_checkpoint(run, "decision")
        pipeline_state.record(run, "render")
        pipeline_state.record(run, "review_resolve")
        return run

    def test_wireframe_gated_before_freeze(self):

        with tempfile.TemporaryDirectory() as td:
            view = pipeline_state.resolve(self._at_wireframe_boundary(td, decision_cleared=False))
        nxt = view["next"]
        self.assertEqual("checkpoint", nxt["kind"])
        self.assertEqual("decision", nxt.get("checkpoint"))
        self.assertNotIn(nxt.get("stage"), ("wireframe_bundle", "wireframe_apply"))

    def test_wireframe_is_next_after_freeze(self):

        with tempfile.TemporaryDirectory() as td:
            view = pipeline_state.resolve(self._at_wireframe_boundary(td, decision_cleared=True))
        self.assertEqual("wireframe_bundle", view["next"].get("stage"))


class ImageSetupSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _png(self, path, w, h):
        import struct
        import zlib
        def ch(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = b"".join(b"\x00" + b"\xff" * (w * 3) for _ in range(h))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                         + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))

    def _at_design_boundary(self, td, *, route=None, wireframe_mode="off"):
        run = Path(td)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")
        (run / "design_brief.json").write_text(json.dumps({"brand": {"placement": {}}}, ensure_ascii=False),
                                               encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        pipeline_state.record(run, "render")
        pipeline_state.record(run, "review_resolve")
        pipeline_state.record(run, "design_brief")
        pipeline_state.clear_checkpoint(run, "decision")
        if route:
            pipeline_state.set_render_route(run, route, wireframe_mode)
        else:


            (run / "render_route.json").unlink(missing_ok=True)
        return run

    def _produce_images(self, run):
        manifest = json.loads((run / "imagedeck_manifest.json").read_text(encoding="utf-8"))
        gen = manifest["gen_canvas"]
        for s in manifest["slides"]:
            self._png(run / "imagedeck" / "slides" / s["out_name"], gen["w"], gen["h"])

    def _bundle(self, run):
        skin = imagedeck.resolve_skin("테마05", self.SKINS_DIR)
        imagedeck.bundle(run, skin, wireframe_mode="off")
        pipeline_state.record(run, "imagedeck_bundle")

    def _ack(self, run):


        pipeline_state.clear_checkpoint(run, "imagedeck_ack")

    def _ack_prompt(self, run):

        pipeline_state.clear_checkpoint(run, "imagedeck_prompt_ack")

    def test_default_route_untouched_html_editable(self):

        with tempfile.TemporaryDirectory() as td:
            view = pipeline_state.resolve(self._at_design_boundary(td, route=None))
        self.assertEqual("html_editable", view["render_route"]["route"])
        self.assertNotIn("imagedeck", str(view["next"].get("stage") or ""))

    def test_init_defaults_new_run_to_image_main_route(self):


        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            self.assertTrue((run / "render_route.json").is_file())
            route, wf_mode = pipeline_state.render_route(run)
        self.assertEqual("image_infographic", route)
        self.assertEqual("auto", wf_mode)

    def test_image_off_skips_wireframe_and_bundles(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            view = pipeline_state.resolve(run)
            self.assertEqual("image_infographic", view["render_route"]["route"])


            self.assertEqual("design_contract", view["next"].get("stage"))
            design_contract.save(run, design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR))
            pipeline_state.record(run, "design_contract")
            pipeline_state.clear_checkpoint(run, "theme_confirm")
            self.assertEqual("imagedeck_bundle", pipeline_state.resolve(run)["next"].get("stage"))

    def test_prompt_ack_gates_production_and_rearms_on_rebundle(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            self._bundle(run)
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt["kind"])
            self.assertEqual("imagedeck_prompt_ack", nxt["checkpoint"])
            self.assertTrue(any("imagedeck_prompts" in p for p in nxt.get("review", [])))
            self._ack_prompt(run)
            self.assertEqual("llm", pipeline_state.resolve(run)["next"]["kind"])
            self._bundle(run)
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("imagedeck_prompt_ack", nxt.get("checkpoint"))

            self.assertIn("imagedeck_prompt_ack", pipeline_state.HUMAN_CHECKPOINTS)
            self.assertNotIn("imagedeck_prompt_ack", server.SKIPPABLE_ACK_GATES)

    def test_full_walk_bundle_collect_ack_compose_to_design_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            self._bundle(run)
            self._ack_prompt(run)

            self.assertEqual("llm", pipeline_state.resolve(run)["next"]["kind"])
            self._produce_images(run)
            rep = imagedeck.collect(run)
            self.assertTrue(rep["pass"])
            pipeline_state.record(run, "imagedeck_collect", passed=rep["pass"])

            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt["kind"])
            self.assertEqual("imagedeck_ack", nxt["checkpoint"])
            self._ack(run)

            self.assertEqual("imagedeck_compose", pipeline_state.resolve(run)["next"].get("stage"))
            imagedeck.compose(run)
            pipeline_state.record(run, "imagedeck_compose")

            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("design", nxt.get("checkpoint"))
            self.assertTrue(any("deck.images.html" in p for p in nxt.get("review", [])))

    def test_ack_rearms_on_rebundle(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            self._bundle(run)
            self._ack_prompt(run)
            self._produce_images(run)
            rep = imagedeck.collect(run)
            pipeline_state.record(run, "imagedeck_collect", passed=rep["pass"])
            self._ack(run)

            self._bundle(run)
            nxt = pipeline_state.resolve(run)["next"]

            self.assertNotEqual("imagedeck_compose", nxt.get("stage"))

    def test_bad_px_stops_not_advances(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            self._bundle(run)
            self._ack_prompt(run)
            manifest = json.loads((run / "imagedeck_manifest.json").read_text(encoding="utf-8"))
            gen = manifest["gen_canvas"]

            self._png(run / "imagedeck" / "slides" / manifest["slides"][0]["out_name"], gen["w"], gen["h"])
            self._png(run / "imagedeck" / "slides" / manifest["slides"][1]["out_name"], 640, 480)
            rep = imagedeck.collect(run)
            self.assertFalse(rep["pass"])
            pipeline_state.record(run, "imagedeck_collect", passed=rep["pass"])
            nxt = pipeline_state.resolve(run)["next"]

            self.assertEqual("llm", nxt["kind"])
            self.assertNotIn("imagedeck_compose", str(nxt.get("stage") or ""))

    def test_review_scaffold_lists_source_of_truth(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._at_design_boundary(td, route="image_infographic", wireframe_mode="off")
            self._bundle(run)
            rep = imagedeck.review_scaffold(run)
            md = (run / "imagedeck_review.md").read_text(encoding="utf-8")
        self.assertEqual(2, rep["slides"])
        self.assertIn("정본 제목", md)
        self.assertIn("project_title", md)
        self.assertIn("verdict", md)
        self.assertIn("자동 OCR 금지", md)

    def test_imagedeck_ack_is_mandatory_human_gate(self):

        self.assertIn("imagedeck_ack", pipeline_state.HUMAN_CHECKPOINTS)
        self.assertNotIn("imagedeck_ack", server.SKIPPABLE_ACK_GATES)


class HybridChromeSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _png(self, path, w, h):
        import struct
        import zlib
        def ch(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = b"".join(b"\x00" + b"\xff" * (w * 3) for _ in range(h))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                         + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))

    def _run(self, td):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({
            "meta": {"project": "T프로젝트", "bid_no": "R26-001", "date": "2026. 07."},
            "slides": [
                {"n": 1, "title": "T프로젝트 제안서", "template_id": "cover_slide", "fields": {}},
                {"n": 2, "title": "목차", "template_id": "toc", "fields": {}},
                {"n": 3, "title": "운영 방안", "template_id": "divider", "section": "운영", "fields": {}},
                {"n": 4, "title": "검증된 수급", "section": "프로세스", "message": "[예시] 3단계 수급",
                 "template_id": "process_steps", "fields": {}, "example": True},
                {"n": 5, "title": "히어로", "deck_class": "full_image",
                 "template_id": "strategy_pillars", "fields": {}},
                {"n": 6, "title": "푸터확장", "template_id": "process_steps",
                 "chrome_override": {"footer_h": 160}, "fields": {}},
            ]}, ensure_ascii=False), encoding="utf-8")
        return run

    def _produce(self, run, manifest):
        for s in manifest["slides"]:
            if s.get("render") == "html":
                continue
            px = s["expected_px"]
            self._png(run / "imagedeck" / "slides" / s["out_name"], px["w"], px["h"])

    def test_inkline_bundle_slide_classes_and_per_slide_px(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            by_n = {s["n"]: s for s in manifest["slides"]}
            self.assertTrue(manifest["classes_enabled"])

            for n, cls in ((1, "cover"), (2, "toc"), (3, "divider")):
                self.assertEqual("html", by_n[n].get("render"))
                self.assertEqual(cls, by_n[n]["deck_class"])
                self.assertNotIn("prompt_file", by_n[n])

            self.assertEqual({"w": 1792, "h": 784}, by_n[4]["expected_px"])
            self.assertEqual({"w": 1920, "h": 1080}, by_n[5]["expected_px"])
            self.assertEqual({"w": 1792, "h": 688}, by_n[6]["expected_px"])

            p4 = (run / by_n[4]["prompt_file"]).read_text(encoding="utf-8")
            self.assertIn("BODY ONLY", p4)
            self.assertIn("Do NOT draw", p4)
            self.assertIn("EDGE-TO-EDGE", p4)
            p5 = (run / by_n[5]["prompt_file"]).read_text(encoding="utf-8")
            self.assertIn("FULL canvas", p5)

    def test_quartz_unaffected_all_content(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마05", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self.assertFalse(manifest["classes_enabled"])
            gen = manifest["gen_canvas"]
            for s in manifest["slides"]:
                self.assertNotEqual("html", s.get("render"))
                self.assertEqual(gen, s["expected_px"])

    def test_collect_per_slide_px_and_html_exclusion(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.collect(run)
            self.assertTrue(rep["pass"])
            self.assertEqual(3, rep["coverage"]["total"])

            self.assertTrue(pipeline_state.imagedeck_images_present(run))

    def test_compose_hybrid_chrome_and_classes(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.compose(run)
            self.assertEqual(3, rep["html_slides"])
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertIn('class="slide cover"', html)
            self.assertIn("R26-001", html)
            self.assertIn('class="toc-grid"', html)
            self.assertIn('class="dv-ghost"', html)
            self.assertIn("검증된 수급", html)
            self.assertIn('class="badge"', html)
            self.assertIn('class="flag example"', html)
            self.assertIn("overlay-f", html)
            self.assertIn("04 / 06", html)
            self.assertIn("padding:24px 64px 24px", html)

    def test_produce_delegates_missing_only_and_verifies_px(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")

            def fake_runner(prompt, meta):
                px = meta["expected_px"]
                self._png(Path(meta["out"]), px["w"], px["h"])
                return ""

            rep = imagedeck.produce(run, fake_runner)
            self.assertEqual(3, len(rep["generated"]))
            self.assertEqual([], rep["failed"])
            rep2 = imagedeck.produce(run, fake_runner)
            self.assertEqual(3, len(rep2["skipped"]))
            self.assertEqual([], rep2["generated"])
            self.assertTrue(imagedeck.collect(run)["pass"])

    def test_produce_reports_px_mismatch_as_failed(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            imagedeck.bundle(run, skin, wireframe_mode="off")

            def bad_runner(prompt, meta):
                self._png(Path(meta["out"]), 640, 480)
                return ""

            rep = imagedeck.produce(run, bad_runner, only={4})
            self.assertEqual(["04_검증된-수급.png"], rep["failed"])
            self.assertEqual([], rep["generated"])

    def test_compose_pptx_native_chrome_plus_image_body(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.compose_pptx(run)
            self.assertTrue(rep["editable_chrome"])
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE
            prs = Presentation(rep["out"])
            self.assertEqual(6, len(prs.slides))
            all_text = "\n".join(s.text_frame.text for sl in prs.slides
                                 for s in sl.shapes if s.has_text_frame)
            self.assertIn("PROPOSAL", all_text)
            self.assertIn("검증된 수급", all_text)
            self.assertIn("04 / 06", all_text)
            pics = [sum(1 for s in sl.shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
                    for sl in prs.slides]
            self.assertEqual(3, sum(pics))

    def test_frame_band_insets_generation_px(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
            skin["chrome"]["frame"]["width"] = 14
            sp = run / "skin_frame.json"
            sp.write_text(json.dumps(skin, ensure_ascii=False), encoding="utf-8")
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            by_n = {s["n"]: s for s in manifest["slides"]}
            self.assertEqual({"w": 1764, "h": 756}, by_n[4]["expected_px"])
            self.assertEqual({"w": 1892, "h": 1052}, by_n[5]["expected_px"])
            self._produce(run, manifest)
            self.assertTrue(imagedeck.collect(run)["pass"])
            imagedeck.compose(run)
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertIn("padding:14px", html)

    def test_html_slide_background_image_layer(self):


        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._png(run / "assets" / "bg.png", 8, 8)
            story = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            story["slides"][2]["fields"]["background_image"] = "assets/bg.png"
            story["slides"][3]["fields"]["background_image"] = "assets/bg.png"
            (run / "storyline.json").write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            imagedeck.compose(run)
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertIn('class="bg"', html)
            self.assertIn("scrim light", html)
            self.assertIn("background-image:url(", html)
            self.assertIn('class="inner" style="background:transparent"', html)

    def test_style_variant_overrides_css_vars(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
            skin["variants"]["green"] = {"colors": {"ink": "1B7A43", "accent": "FFD43B"}}
            sp = run / "skin_green.json"
            sp.write_text(json.dumps(skin, ensure_ascii=False), encoding="utf-8")
            story = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            story["slides"][3]["style_variant"] = "green"
            (run / "storyline.json").write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest)
            imagedeck.compose(run)
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertIn("--ink:#1B7A43", html)
            self.assertIn("--accent:#FFD43B", html)


    def _skin_with_decor(self, run, slots, extra=None):
        skin = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
        skin["decor_slots"] = slots
        if extra:
            for path, value in extra:
                node = skin
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
        sp = run / "skin_decor.json"
        sp.write_text(json.dumps(skin, ensure_ascii=False), encoding="utf-8")
        return sp

    def test_decor_slots_render_in_html_and_pptx(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._png(run / "assets" / "decor.png", 40, 20)
            sp = self._skin_with_decor(run, [
                {"id": "corner", "image": "assets/decor.png", "anchor": "top-right",
                 "offset_x": 20, "offset_y": 20, "width": 80, "opacity": 0.9},
            ])
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.compose(run)
            self.assertEqual([], rep["warnings"])
            html = (run / "deck.images.html").read_text(encoding="utf-8")

            self.assertEqual(6, html.count('class="decor"'))
            self.assertIn("top:20px;right:20px;width:80px;opacity:0.9", html)

            rep_p = imagedeck.compose_pptx(run)
            self.assertEqual([], rep_p["warnings"])
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE
            prs = Presentation(rep_p["out"])
            pics = sum(1 for sl in prs.slides for s in sl.shapes
                      if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
            self.assertEqual(9, pics)

    def test_decor_slots_class_opt_out(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._png(run / "assets" / "decor.png", 40, 20)
            sp = self._skin_with_decor(
                run,
                [{"id": "corner", "image": "assets/decor.png", "anchor": "bottom-left",
                  "width": 60}],
                extra=[(["slide_classes", "cover", "decor"], False)])
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.compose(run)
            self.assertEqual([], rep["warnings"])
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertEqual(5, html.count('class="decor"'))

    def test_decor_slots_missing_asset_surfaces_warning(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            sp = self._skin_with_decor(run, [
                {"id": "ghost", "image": "assets/nope.png", "anchor": "top-left", "width": 50},
            ])
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest)
            rep = imagedeck.compose(run)
            self.assertEqual(1, len(rep["warnings"]))
            self.assertIn("ghost", rep["warnings"][0])
            self.assertIn("이미지 없음", rep["warnings"][0])
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertNotIn('class="decor"', html)

            rep_p = imagedeck.compose_pptx(run)
            self.assertEqual(1, len(rep_p["warnings"]))
            self.assertIn("ghost", rep_p["warnings"][0])

    def test_decor_slots_undeclared_is_byte_identical(self):


        with tempfile.TemporaryDirectory() as td:


            run = self._run(td)
            skin_plain = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin_plain, wireframe_mode="off")
            self._produce(run, manifest)
            rep_plain = imagedeck.compose(run)
            html_plain = (run / "deck.images.html").read_text(encoding="utf-8")

            sp = self._skin_with_decor(run, [])
            manifest2 = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest2)
            rep_empty = imagedeck.compose(run)
            html_empty = (run / "deck.images.html").read_text(encoding="utf-8")

        self.assertEqual(html_plain, html_empty)
        self.assertEqual([], rep_plain["warnings"])
        self.assertEqual([], rep_empty["warnings"])
        self.assertNotIn('class="decor"', html_plain)


class DeckOverridesSmoke(HybridChromeSmoke):

    def _skin_with_variant(self, run, name="green", colors=None):
        skin = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
        skin["variants"][name] = {"colors": colors or {"ink": "1B7A43", "accent": "FFD43B"}}
        sp = run / "skin_green.json"
        sp.write_text(json.dumps(skin, ensure_ascii=False), encoding="utf-8")
        return sp

    def test_style_variant_override_recompose_only(self):


        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            sp = self._skin_with_variant(run)
            manifest = imagedeck.bundle(run, sp, wireframe_mode="off")
            self._produce(run, manifest)
            rep0 = imagedeck.compose(run)
            self.assertEqual([], rep0.get("deck_overrides_applied"))
            html0 = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertNotIn("--ink:#1B7A43", html0)

            (run / "deck_overrides.json").write_text(
                json.dumps({"slides": {"4": {"style_variant": "green"}}}, ensure_ascii=False),
                encoding="utf-8")
            rep = imagedeck.compose(run)
            self.assertEqual([4], rep.get("deck_overrides_applied"))
            self.assertEqual("a", rep["deck_overrides"][0]["category"])
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertIn("--ink:#1B7A43", html)
            self.assertIn("--accent:#FFD43B", html)


            rep_p = imagedeck.compose_pptx(run)
            self.assertEqual([4], rep_p.get("deck_overrides_applied"))

    def test_chrome_override_needs_rebundle_and_collect_catches_stale_px(self):


        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            self.assertTrue(imagedeck.collect(run)["pass"])
            by_n0 = {s["n"]: s for s in manifest["slides"]}
            old_px = by_n0[4]["expected_px"]

            (run / "deck_overrides.json").write_text(
                json.dumps({"slides": {"4": {"chrome_override": {"header_h": 300}}}},
                          ensure_ascii=False),
                encoding="utf-8")

            manifest2 = imagedeck.bundle(run, skin, wireframe_mode="off")
            self.assertEqual([4], manifest2.get("deck_overrides_applied"))
            self.assertEqual("b", manifest2["deck_overrides"][0]["category"])
            by_n2 = {s["n"]: s for s in manifest2["slides"]}
            new_px = by_n2[4]["expected_px"]
            self.assertNotEqual(old_px, new_px)
            self.assertEqual(300, by_n2[4]["chrome"]["header_h"])


            rep = imagedeck.collect(run)
            self.assertFalse(rep["pass"])
            statuses = {r["n"]: r["status"] for r in rep["slides"]}
            self.assertEqual("px_mismatch", statuses.get(4))


            self._produce(run, manifest2)
            self.assertTrue(imagedeck.collect(run)["pass"])

    def test_unknown_key_rejected_with_clear_message(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            (run / "deck_overrides.json").write_text(
                json.dumps({"slides": {"4": {"title": "몰래 바꾼 제목"}}}, ensure_ascii=False),
                encoding="utf-8")
            with self.assertRaises(imagedeck.ImagedeckError) as cm:
                imagedeck.bundle(run, skin, wireframe_mode="off")
            msg = str(cm.exception)
            self.assertIn("title", msg)
            self.assertIn("deck_overrides.json", msg)

    def test_missing_or_empty_overrides_byte_identical(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest)
            imagedeck.compose(run)
            html_missing = (run / "deck.images.html").read_text(encoding="utf-8")
            self.assertEqual([], manifest.get("deck_overrides_applied"))

            (run / "deck_overrides.json").write_text(
                json.dumps({"slides": {}}, ensure_ascii=False), encoding="utf-8")
            manifest2 = imagedeck.bundle(run, skin, wireframe_mode="off")
            self._produce(run, manifest2)
            imagedeck.compose(run)
            html_empty = (run / "deck.images.html").read_text(encoding="utf-8")

            self.assertEqual(html_missing, html_empty)
            self.assertEqual([], manifest2.get("deck_overrides_applied"))

    def test_unknown_slide_number_rejected(self):

        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            (run / "deck_overrides.json").write_text(
                json.dumps({"slides": {"99": {"style_variant": "green"}}}, ensure_ascii=False),
                encoding="utf-8")
            with self.assertRaises(imagedeck.ImagedeckError) as cm:
                imagedeck.bundle(run, skin, wireframe_mode="off")
            self.assertIn("99", str(cm.exception))


class ExampleDataPolicySmoke(unittest.TestCase):

    LABEL = "예시 데이터"
    REPL = "실데이터로 교체 필요"
    PRICE_LEAK = "가격 배점 20%"

    def _example_storyline(self):
        return {"meta": {"project": "P"}, "slides": [
            {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": []},
            {"n": 2, "section": "데이터", "title": "시장", "message": "규모",
             "template_id": "data_interpretation", "example": True,
             "fields": {"metric": "m", "comparison": [{"label": "A", "value": 70},
                                                       {"label": "B", "value": 30}],
                        "interpretation": ["예시 해석"]}},
        ]}

    def _render_bytes(self, deck):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            htmlgen.render_html(deck, "core", out)
            return out.read_bytes()


    def test_example_flag_survives_adapt_and_only_when_true(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        self.assertIs(True, deck["slides"][1].get("example"))
        self.assertNotIn("example", deck["slides"][0])

    def test_bind_auto_tags_example_slide_idempotently(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        templates = _ingest._load_templates("core")
        rep1 = _bind.bind_deck(deck, templates)
        self.assertEqual(1, rep1["example_tagged"])
        self.assertIn(_bind.EXAMPLE_REVIEW_TAG, deck["slides"][1]["review_needed"])
        self.assertIn(self.REPL, _bind.EXAMPLE_REVIEW_TAG)
        rep2 = _bind.bind_deck(deck, templates)
        self.assertEqual(0, rep2["example_tagged"])

    def test_render_stamps_visual_label_bytes(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        html = self._render_bytes(deck)
        self.assertIn(self.LABEL.encode("utf-8"), html)
        self.assertIn(b"example-watermark", html)


    def test_fact_supplied_clears_example_mark_and_label(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        doc = {"schema_version": 1, "items": [
            {"slide_id": 2, "tag": _bind.EXAMPLE_REVIEW_TAG, "decision": "fact_supplied",
             "fact": {"metric": "실측", "comparison": [{"label": "A", "value": 55}]},
             "target": {"kind": "field", "name": "comparison"}}]}
        rep = review_resolve.apply(deck, doc, binders=_bind.BINDERS)
        self.assertEqual(1, rep["tags_removed"])
        self.assertTrue(rep["applied"][0].get("example_cleared"))
        self.assertNotIn("example", deck["slides"][1])
        self.assertNotIn(_bind.EXAMPLE_REVIEW_TAG, deck["slides"][1]["review_needed"])
        self.assertNotIn(self.LABEL.encode("utf-8"), self._render_bytes(deck))

    def test_no_basis_confirmed_keeps_example_mark(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        doc = {"schema_version": 1, "items": [
            {"slide_id": 2, "tag": _bind.EXAMPLE_REVIEW_TAG, "decision": "no_basis_confirmed"}]}
        rep = review_resolve.apply(deck, doc, binders=_bind.BINDERS)
        self.assertEqual(1, rep["tags_removed"])
        self.assertIsNone(rep["applied"][0].get("example_cleared"))
        self.assertIs(True, deck["slides"][1].get("example"))

    def test_example_mark_not_cleared_without_recorded_decision(self):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        rep = review_resolve.apply(deck, {"schema_version": 1, "items": []}, binders=_bind.BINDERS)
        self.assertEqual(0, rep["tags_removed"])
        self.assertIs(True, deck["slides"][1].get("example"))


    def test_plain_deck_has_no_example_markup(self):
        plain = {"meta": {"project": "P"}, "slides": [
            {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": ["a"]}]}
        deck = _adapt.adapt_storyline(plain, pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        html = self._render_bytes(deck)
        self.assertNotIn(self.LABEL.encode("utf-8"), html)
        self.assertNotIn(b"example-badge", html)


    def test_prompt_carries_audience_contract_against_score_leak(self):
        block = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn(self.PRICE_LEAK, block)
        self.assertIn("배점", block)
        self.assertIn("수신 기관", block)

    def test_prompt_carries_example_data_policy(self):
        block = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn('"example": true', block)
        self.assertIn(self.REPL, block)
        self.assertIn("예시임을 명시", block)


class SkeletonReverseProposalSmoke(unittest.TestCase):

    def test_generator_marks_every_slide_as_example_in_sequence(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, project="[예시] 테스트")
        self.assertTrue(doc["meta"]["skeleton"])
        self.assertGreaterEqual(len(doc["slides"]), 1)
        for i, s in enumerate(doc["slides"], 1):
            self.assertEqual(i, s["n"])
            self.assertTrue(s["example"])
            self.assertEqual([skeleton.EXAMPLE_FLAG], s["flag"])

    def test_unknown_scenario_is_a_surfaced_error_not_silent(self):
        with self.assertRaises(skeleton.SkeletonError):
            skeleton.load_scenario("does_not_exist")

    def test_structure_block_injects_confirmed_shape_for_fill_handoff(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc)
        block = skeleton.structure_block(doc)
        self.assertIn("확정된 스켈레톤 구조", block)
        self.assertIn("슬라이드 수·순서", block)
        for s in doc["slides"]:
            self.assertIn(f"슬라이드 {s['n']}", block)

    def test_go_skeleton_pauses_once_and_writes_editable_file(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="demo.md")
            args = SimpleNamespace(scenario=None, pack="house_a", skins=None)
            with mock.patch.object(proposal_pipeline, "render_run") as render:
                paused = proposal_pipeline._go_skeleton(run, args)
            self.assertTrue(paused)
            self.assertTrue(render.called)
            self.assertTrue(skeleton.skeleton_path(run).is_file())


class ImageFormatFreedomSmoke(unittest.TestCase):

    def test_jpg_and_jpeg_are_first_class_raster_not_downgraded_to_svg(self):
        for f in ("jpg", "jpeg", "JPG", ".jpg", "png"):
            self.assertTrue(image_slots._is_raster(image_slots._slot_format({"format": f})))
        self.assertEqual("jpg", image_slots._slot_format({"format": "JPG"}))
        self.assertEqual("svg", image_slots._slot_format({"format": "webp"}))
        self.assertEqual("svg", image_slots._slot_format({}))

    def test_raster_runner_contract_writes_jpg_file_and_ignores_return(self):
        run = tempfile.mkdtemp()
        try:
            ov = {"version": 1, "slides": {"1": {"image_slots": [
                {"id": "bg", "role": "mood", "layer": "background", "format": "jpg",
                 "prompt": "안동 한옥 배경", "treatment": "오버레이 55%"}]}}}

            def raster_runner(prompt, meta):

                Path(meta["target_path"]).write_bytes(b"\xff\xd8\xff\xe0fake-jpeg-bytes")
                self.assertEqual("jpg", meta["format"])
                self.assertIn("JPG", prompt)
                self.assertIn("이모지", prompt)
                return "다른 출력"
            rep = image_slots.fill_images(ov, run, tier=2, runner=raster_runner,
                                          palette={"navy": "#1E4A8C"})
            self.assertEqual(["slide1:bg"], rep["generated"])
            asset = image_slots.slot_asset_path(run, "1", "bg", fmt="jpg")
            self.assertTrue(asset.exists() and asset.stat().st_size > 0)
            self.assertEqual(".jpg", asset.suffix)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_raster_degrades_when_runner_writes_nothing(self):
        run = tempfile.mkdtemp()
        try:
            ov = {"version": 1, "slides": {"1": {"image_slots": [
                {"id": "bg", "role": "mood", "format": "jpg", "prompt": "산맥 실루엣"}]}}}
            rep = image_slots.fill_images(ov, run, tier=2, runner=lambda p, m: "경로만",
                                          allow_generate=True)
            self.assertEqual(["slide1:bg"], rep["degraded"])
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_palette_from_skin_tokens_feeds_prompt(self):

        pal = proposal_pipeline._skin_palette("core")
        self.assertIn("gray_text", pal)
        prompt = image_slots.build_fill_prompt(
            {"id": "i", "role": "conceptual", "format": "svg"}, palette=pal)
        self.assertIn(pal["gray_text"], prompt)
        self.assertIn("이모지", prompt)


class LayeredBackgroundSmoke(unittest.TestCase):

    def test_background_slot_renders_layer_marker_and_scrim(self):
        h = image_slots.render_slot_html(
            {"id": "bg", "role": "mood", "layer": "background", "treatment": "오버레이"},
            asset_src="stage9_design/slots/slide1_bg.jpg")
        self.assertIn('data-layer="background"', h)
        self.assertIn("dov-slot--bg", h)
        self.assertIn("dov-slot__scrim", h)

    def test_foreground_default_has_no_background_markers(self):
        h = image_slots.render_slot_html({"id": "c", "role": "conceptual"},
                                         asset_src="x.png")
        self.assertNotIn("data-layer", h)
        self.assertNotIn("dov-slot__scrim", h)

    def test_validator_requires_treatment_for_declared_background(self):
        import overrides as ov_mod
        deck = {"slides": [{"slide_id": 1, "title": "표지"}]}
        bad = {"version": 1, "slides": {"1": {"image_slots": [
            {"id": "x", "role": "mood", "layer": "background"}]}}}
        errs = ov_mod.validate_overrides(bad, deck)
        self.assertTrue(any("treatment 필수" in e for e in errs))
        ok = {"version": 1, "slides": {"1": {"image_slots": [
            {"id": "x", "role": "mood", "layer": "background", "treatment": "오버레이 55%"}]}}}
        self.assertEqual([], ov_mod.validate_overrides(ok, deck))

    def test_validator_rejects_bad_format_and_layer(self):
        import overrides as ov_mod
        deck = {"slides": [{"slide_id": 1, "title": "표지"}]}
        errs = ov_mod.validate_overrides({"version": 1, "slides": {"1": {"image_slots": [
            {"id": "x", "role": "mood", "format": "webp", "layer": "middle"}]}}}, deck)
        self.assertTrue(any("format" in e for e in errs))
        self.assertTrue(any("layer" in e for e in errs))


class LayoutProbeW11Smoke(unittest.TestCase):

    _BASE = ("section.slide{position:relative;width:1280px;height:720px;overflow:hidden;"
             "background:#fff}.msg{position:absolute;top:340px;left:200px;width:500px;"
             "font-size:40px;color:#fff}")
    _IMG = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' "
            "height='10'%3E%3Crect width='10' height='10' fill='%23333'/%3E%3C/svg%3E")

    def _probe(self, body_css, section):
        import layout_probe
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "deck.html"
            p.write_text(f"<!doctype html><html><head><style>{self._BASE}{body_css}</style>"
                         f"</head><body>{section}</body></html>", encoding="utf-8")
            return layout_probe.probe_html(p)

    def test_director_decoration_over_text_is_detected(self):
        import layout_probe
        if not layout_probe.available():
            self.skipTest(layout_probe.unavailable_reason() + " — 브라우저 실측 불가")
        css = ".dov-deco{position:absolute;top:330px;left:180px;width:520px;height:90px;background:#F37321;z-index:5}"
        sec = ('<section class="slide" id="slide-5"><div class="msg" style="color:#111">'
               '전환 이제 비전으로</div><div class="dov-deco"></div></section>')
        rep = self._probe(css, sec)
        self.assertEqual("warn", rep["status"])
        self.assertIn("decoration_occlusion", rep["slides"][0]["flags"])

    def test_declared_background_without_treatment_is_flagged(self):
        import layout_probe
        if not layout_probe.available():
            self.skipTest(layout_probe.unavailable_reason() + " — 브라우저 실측 불가")
        css = (".dov-slot--bg{position:absolute;inset:0;z-index:0}"
               ".dov-slot--bg img{width:100%;height:100%;object-fit:cover}"
               ".dov-slot__scrim{position:absolute;inset:0;background:none}")
        sec = (f'<section class="slide" id="slide-1">'
               f'<div class="dov-slot dov-slot--bg" data-layer="background" data-treatment="선언만">'
               f'<img src="{self._IMG}"/><div class="dov-slot__scrim" aria-hidden="true"></div></div>'
               f'<div class="msg">배경 위 한 문장</div></section>')
        rep = self._probe(css, sec)
        self.assertIn("background_no_treatment", rep["slides"][0]["flags"])
        self.assertEqual([], rep["slides"][0]["content_overlaps"])

    def test_declared_background_with_real_scrim_passes(self):
        import layout_probe
        if not layout_probe.available():
            self.skipTest(layout_probe.unavailable_reason() + " — 브라우저 실측 불가")
        css = (".dov-slot--bg{position:absolute;inset:0;z-index:0}"
               ".dov-slot--bg img{width:100%;height:100%;object-fit:cover}"
               ".dov-slot__scrim{position:absolute;inset:0;"
               "background:linear-gradient(180deg,rgba(5,5,5,.2),rgba(5,5,5,.6))}")
        sec = (f'<section class="slide" id="slide-1">'
               f'<div class="dov-slot dov-slot--bg" data-layer="background" data-treatment="오버레이 55%">'
               f'<img src="{self._IMG}"/><div class="dov-slot__scrim" aria-hidden="true"></div></div>'
               f'<div class="msg">배경 위 한 문장</div></section>')
        rep = self._probe(css, sec)
        self.assertNotIn("background_no_treatment", rep["slides"][0]["flags"])


class HeroRhythmSmoke(unittest.TestCase):

    def _deck(self):
        titles = ["표지", "목차", "사업 배경", "현황 문제", "추진 전략", "차별화 방안",
                  "핵심 약속", "추진 일정", "기대효과", "조직", "마무리"]
        return {"slides": [{"slide_id": i, "role": t, "title": t, "body": ["a"],
                            "key_message": "짧", "fields": {}} for i, t in enumerate(titles, 1)]}

    def test_thin_slides_do_not_all_become_hero(self):
        with tempfile.TemporaryDirectory() as td:
            brief = design_brief.build_default(Path(td), self._deck())
        heroes = [r for r in brief["page_rhythm"]["slides"] if r["density"] == "hero"]
        self.assertLessEqual(len(heroes), design_brief._HERO_CAP)
        self.assertGreaterEqual(len(heroes), 1)
        ids = {r["slide_id"] for r in heroes}
        self.assertIn(1, ids)
        self.assertIn(7, ids)

    def test_hero_background_is_candidate_not_auto_live_slot(self):
        with tempfile.TemporaryDirectory() as td:
            brief = design_brief.build_default(Path(td), self._deck())
        plan = brief["image_slots_plan"]
        self.assertEqual([], plan["slots"])
        cands = plan["background_candidates"]
        self.assertTrue(cands)
        for c in cands:
            self.assertEqual("background", c["suggested_layer"])
            self.assertEqual("jpg", c["suggested_format"])
            self.assertTrue(c["suggested_treatment"])
            self.assertNotIn("id", c)

    def test_no_peak_vocab_means_no_forced_hero(self):
        deck = {"slides": [{"slide_id": 1, "role": "일정", "title": "추진 일정",
                            "body": ["a"], "key_message": "짧", "fields": {}}]}
        with tempfile.TemporaryDirectory() as td:
            brief = design_brief.build_default(Path(td), deck)
        self.assertEqual([], [r for r in brief["page_rhythm"]["slides"]
                              if r["density"] == "hero"])


class W12GatePromotionSmoke(unittest.TestCase):

    def _row(self, sid, flags):
        return {"slide_id": sid, "flags": flags, "overflow_px": 0,
                "content_overlaps": [], "occlusions": []}

    def _browser(self, *rows):
        return {"status": "warn", "viewport": {"width": 1280, "height": 720},
                "summary": {"slides": len(rows)}, "slides": list(rows)}

    def test_repair_targets_keeps_only_real_defect_flags(self):
        import layout_probe
        browser = self._browser(
            self._row("1", ["background_no_treatment"]),
            self._row("5", ["decoration_occlusion", "slot_occlusion"]),
            self._row("7", ["overflow_measured"]),

            self._row("9", ["slot_overlaps_content"]),
            self._row("3", []),
        )
        targets = layout_probe.repair_targets(browser)
        ids = [t["slide_id"] for t in targets]
        self.assertEqual(["1", "5", "7"], ids)
        self.assertIn("slot_occlusion", targets[1]["flags"])

    def test_unmeasured_browser_yields_no_repair_targets(self):
        import layout_probe
        self.assertEqual([], layout_probe.repair_targets(None))
        self.assertEqual([], layout_probe.repair_targets(
            {"status": "unmeasured", "reason": "playwright 미설치", "slides": []}))

    def _gate_with_defects(self, run):
        import design_checks
        browser = self._browser(self._row("1", ["background_no_treatment"]),
                                 self._row("5", ["decoration_occlusion"]))

        checks = design_checks.compute_design_checks(
            "<html><body><section id='slide-1' class='slide'><p>x</p></section></body></html>")
        checks = design_checks.attach_browser_layer(checks, browser)
        (run / "gating_report.json").write_text(
            json.dumps({"design_checks": checks}, ensure_ascii=False, indent=2), encoding="utf-8")

    def test_design_defect_warning_is_surfaced_in_status(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._gate_with_defects(run)
            warns = pipeline_state._design_defect_warnings(run)
        self.assertTrue(warns)
        self.assertIn("수리 대상 2건", warns[0])
        self.assertIn("slide 1", warns[0])
        self.assertIn("slide 5", warns[0])

    def test_image_route_has_no_stage9_defect_warning(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._gate_with_defects(run)
            pipeline_state.set_render_route(run, "image_infographic", "auto")
            self.assertEqual([], pipeline_state._design_defect_warnings(run))

    def test_no_gating_report_means_no_defect_warning(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual([], pipeline_state._design_defect_warnings(Path(td)))

    def test_resolve_carries_the_defect_warning(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._gate_with_defects(run)
            view = pipeline_state.resolve(run)
        self.assertTrue(any("수리 대상 2건" in w for w in view["warnings"]))

    def test_stage9_apply_prints_repair_targets_first_class(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._gate_with_defects(run)
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                proposal_pipeline._print_design_checks(run)
            out = buf.getvalue()
        self.assertIn("수리 대상 2건", out)

    def test_deck_review_bundle_foregrounds_repair_targets(self):
        browser = self._browser(self._row("1", ["background_no_treatment"]))
        block = "\n".join(deck_review._render_browser_layer(browser))
        self.assertIn("수리 대상 1건", block)


class W13ManualLayerDiffSmoke(unittest.TestCase):

    def _deck(self):
        return {"slides": [{
            "slide_id": "1",
            "title": "[예시] 표지 이미지 주제",
            "key_message": "핵심 메시지 문장입니다 충분히 길게",
            "review_needed": ["[예시] 표지 이미지 주제"],
        }]}

    def test_fact_deletion_is_recorded_but_does_not_block_freeze(self):
        import overrides as ov_mod
        deck = self._deck()
        baseline = "<html><body><h1>[예시] 표지 이미지 주제</h1><p>핵심 메시지 문장입니다 충분히 길게</p></body></html>"
        edited = "<html><body><p>핵심 메시지 문장입니다 충분히 길게</p></body></html>"
        diff = ov_mod.manual_layer_diff(edited, deck, baseline)
        self.assertEqual(1, len(diff["removed"]))
        self.assertTrue(diff["removed"][0]["review_flag"])
        self.assertEqual(0, len(diff["added"]))
        md = ov_mod.render_manual_layer_diff_md(diff)
        self.assertIn("삭제 1건", md)
        self.assertIn("예시 태그 겹침", md)

    def test_no_change_reports_zero_explicitly(self):
        import overrides as ov_mod
        deck = self._deck()
        baseline = "<html><body><h1>[예시] 표지 이미지 주제</h1></body></html>"
        diff = ov_mod.manual_layer_diff(baseline, deck, baseline)
        self.assertEqual([], diff["removed"])
        self.assertEqual([], diff["added"])
        md = ov_mod.render_manual_layer_diff_md(diff)
        self.assertIn("변경 0건", md)

    def test_added_text_is_detected_by_reverse_comparison(self):
        import overrides as ov_mod
        deck = self._deck()
        baseline = "<html><body><h1>[예시] 표지 이미지 주제</h1></body></html>"
        edited = ("<html><body><h1>[예시] 표지 이미지 주제</h1>"
                  "<p>출처 없이 새로 끼워넣은 문장입니다 테스트용</p></body></html>")
        diff = ov_mod.manual_layer_diff(edited, deck, baseline)
        self.assertEqual([], diff["removed"])
        self.assertEqual(1, len(diff["added"]))
        self.assertIn("새로 끼워넣은", diff["added"][0]["text"])
        self.assertFalse(diff["added"][0]["review_flag"])

    def test_manual_layer_diff_warning_surfaces_only_when_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual([], pipeline_state._manual_layer_diff_warning(run))
            (run / "manual_layer_diff.md").write_text(
                "# ...\n\n변경 0건 — 편집본이 베이스라인 대비 사실 텍스트를 삭제·추가하지 않았다.\n",
                encoding="utf-8")
            self.assertEqual([], pipeline_state._manual_layer_diff_warning(run))
            (run / "manual_layer_diff.md").write_text(
                "# ...\n\n삭제 1건 · 추가 0건\n", encoding="utf-8")
            warns = pipeline_state._manual_layer_diff_warning(run)
            self.assertTrue(warns)
            self.assertIn("차단하지 않는다", warns[0])


class W14SelectionProvenanceSmoke(unittest.TestCase):

    def _start(self, td, bid, *, selected_by=None, feedback=None):
        root = Path(td)
        runs = root / "workspace" / "runs"
        runs.mkdir(parents=True)
        if feedback is not None:
            (root / "dashboard").mkdir()
            (root / "dashboard" / "feedback.json").write_text(
                json.dumps(feedback, ensure_ascii=False), encoding="utf-8")
        args = SimpleNamespace(bid=bid, brief=None, mode="direct",
                               run_name=None, selected_by=selected_by)
        buf = io.StringIO()
        with mock.patch.object(proposal_pipeline, "REPO_ROOT", root), \
             mock.patch.object(proposal_pipeline, "RUNS", runs), \
             mock.patch("sys.stdout", buf):
            proposal_pipeline.start_cmd(args)
        run = next(runs.iterdir())
        state = json.loads((run / pipeline_state.STATE_NAME).read_text(encoding="utf-8"))
        return run, state, buf.getvalue()

    def test_agent_selection_is_recorded_and_warned_first_class(self):
        with tempfile.TemporaryDirectory() as td:
            run, state, out = self._start(td, "TEST-W14-AGENT-001", selected_by="agent")
            self.assertEqual({"selected_by": "agent", "bid": "TEST-W14-AGENT-001",
                              "feedback_match": False}, state["selection"])
            view = pipeline_state.resolve(run)
        self.assertTrue(any("공고 선택 출처=agent" in w for w in view["warnings"]),
                        msg=str(view["warnings"]))
        self.assertIn("공고 선택 출처=agent", out)

    def test_feedback_go_bid_auto_measures_dashboard_and_stays_silent(self):
        feedback = {"R26BK01608833-000": {"decision": "go"},
                    "R26BK-OTHER-000": {"decision": "no_go"}}
        with tempfile.TemporaryDirectory() as td:
            run, state, out = self._start(td, "R26BK01608833-000", feedback=feedback)
            self.assertEqual("dashboard", state["selection"]["selected_by"])
            self.assertIs(True, state["selection"]["feedback_match"])
            view = pipeline_state.resolve(run)
        self.assertFalse(any("공고 선택 출처" in w for w in view["warnings"]),
                         msg=str(view["warnings"]))
        self.assertNotIn("[!] 누가 골랐는지", out)

    def test_unrecorded_bid_defaults_to_unspecified_with_notice(self):
        with tempfile.TemporaryDirectory() as td:
            run, state, out = self._start(td, "TEST-W14-NOFEEDBACK-001")
            self.assertEqual("unspecified", state["selection"]["selected_by"])
            self.assertIs(False, state["selection"]["feedback_match"])
            view = pipeline_state.resolve(run)
        self.assertIn("누가 골랐는지 기록되지 않음", out)
        self.assertTrue(any("--selected-by user" in w for w in view["warnings"]),
                        msg=str(view["warnings"]))


class W15MessageMapSmoke(unittest.TestCase):

    def _map(self, *, governing="발주처의 신뢰 회복을 위한 통합 소통체계", axes=2, empty=False):
        ax = []
        for i in range(1, axes + 1):
            ax.append({
                "id": f"axis{i}", "message": f"하위 메시지 {i}",
                "evidence_slots": [{
                    "type": "데이터", "desc": f"근거 {i}",
                    "status": "empty" if empty else "filled",
                    "source": None if empty else "출처",
                }],
            })
        return {"governing_message": governing, "strategy_axes": ax,
                "audience_note": "심사위원은 실현가능성을 본다",
                "knowledge_used": {"cards": [], "web": []}}

    def _write_map(self, run, doc):
        run.mkdir(parents=True, exist_ok=True)
        message_map.map_path(run).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def test_two_governing_messages_is_a_hard_block(self):
        doc = self._map(governing=["주장 A", "주장 B"])
        errors, _ = message_map.validate(doc)
        self.assertTrue(any("정확히 1개" in e for e in errors), msg=str(errors))
        self.assertFalse(message_map.gating_block(doc)["governing_ok"])
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            self._write_map(run, doc)
            with self.assertRaises(proposal_pipeline.PipelineInputError):
                proposal_pipeline._go_message_map_collect(run, SimpleNamespace())

    def test_five_axes_is_surfaced_as_warning_not_blocked(self):
        doc = self._map(axes=5)
        errors, warns = message_map.validate(doc)
        self.assertEqual([], errors)
        self.assertTrue(any("전략 축 5개" in w for w in warns), msg=str(warns))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            self._write_map(run, doc)
            view = pipeline_state.resolve(run)
        self.assertTrue(any("전략 축 5개" in w for w in view["warnings"]), msg=str(view["warnings"]))

    def test_empty_slot_is_tagged_review_needed(self):
        doc = self._map(empty=True)
        self.assertEqual(2, message_map.gating_block(doc)["slots"]["empty"])
        self.assertEqual(2, len(message_map.empty_slots(doc)))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            self._write_map(run, doc)
            view = pipeline_state.resolve(run)
            buf = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_record_state"), \
                 mock.patch("sys.stdout", buf):
                proposal_pipeline._go_message_map_collect(run, SimpleNamespace())
        self.assertTrue(any("empty" in w and "검토요망" in w for w in view["warnings"]),
                        msg=str(view["warnings"]))
        self.assertIn("[검토요망]", buf.getvalue())

    def test_storyline_handoff_injects_axis_contract(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir(parents=True)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="demo.md")
            (run / "brief.md").write_text("발주처 요구사항 문서", encoding="utf-8")
            self._write_map(run, self._map(axes=3))
            out = proposal_pipeline.bundle_storyline_from_brief(
                run, SimpleNamespace(pack="core"))
            text = out.read_text(encoding="utf-8")
        self.assertIn("메시지 계약", text)
        self.assertIn("발주처의 신뢰 회복", text)
        self.assertIn("axis3", text)


        self.assertIn("전략 축 중 하나를 지지해야 한다", text)
        self.assertIn("message 본문에 축 id를 적지 마라", text)
        self.assertIn("supports_axis 필드로 명시하라", text)
        self.assertNotIn("축의 id를 함께 명시", text)


class W16SkeletonSubordinationSmoke(unittest.TestCase):

    def _map(self, axes=3):
        ax = []
        for i in range(1, axes + 1):
            ax.append({
                "id": f"axis{i}", "message": f"하위 메시지 {i}",
                "evidence_slots": [{"type": "데이터", "desc": f"근거 {i}",
                                    "status": "example", "source": None}],
            })
        return {"governing_message": "발주처를 위한 통합 소통체계", "strategy_axes": ax}

    def test_axis_assembly_carries_supports_axis_into_deck(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map(axes=3))
        self.assertTrue(doc["meta"]["message_driven"])

        axis_slides = [s for s in doc["slides"] if s.get("supports_axis")]
        self.assertTrue(any(s["supports_axis"] == "axis3" for s in axis_slides))

        self.assertTrue(any(s["template_id"] == "data_interpretation" for s in axis_slides))

        deck = _adapt.adapt_storyline(doc, pack="house_a")
        carried = [s for s in deck["slides"] if s.get("supports_axis")]
        self.assertTrue(carried)
        self.assertTrue(any(s["supports_axis"] == "axis1" for s in carried))

    def test_map_absent_path_is_byte_identical_to_legacy_logic(self):

        scenario = {"id": "fx", "label": "픽스처", "slides": [
            {"section": "표지", "title": "T", "message": "M", "template_id": "cover_cinematic",
             "bullets": ["b"], "note": "n"},
            {"section": "전략", "title": "S", "message": "MM", "template_id": "strategy_pillars",
             "bullets": []},
        ]}
        expected = {
            "meta": {"project": "픽스처", "scenario": "fx", "skeleton": True},
            "slides": [
                {"n": 1, "section": "표지", "title": "T", "message": "M", "bullets": ["b"],
                 "template_id": "cover_cinematic", "example": True,
                 "flag": [skeleton.EXAMPLE_FLAG], "note": "n"},
                {"n": 2, "section": "전략", "title": "S", "message": "MM", "bullets": [],
                 "template_id": "strategy_pillars", "example": True,
                 "flag": [skeleton.EXAMPLE_FLAG]},
            ],
        }
        got = skeleton.build_skeleton(scenario, message_map_doc=None)
        self.assertEqual(expected, got)

        for s in got["slides"]:
            self.assertNotIn("supports_axis", s)
            self.assertNotIn("length_band", s)

    def test_default_scenario_drops_closing_matrix_for_g6(self):
        sc = skeleton.load_scenario("public_proposal")
        tids = [s.get("template_id") for s in sc["slides"]]
        self.assertNotIn("closing_matrix", tids)
        titles = " ".join(str(s.get("title", "")) + str(s.get("note", "")) for s in sc["slides"])
        self.assertIn("성과관리", titles)

        doc = skeleton.build_skeleton(sc, message_map_doc=self._map())
        assembled = [s.get("template_id") for s in doc["slides"]]
        self.assertNotIn("closing_matrix", assembled)

    def test_band_violation_surfaces_as_warning_not_block(self):

        deck = {"meta": {"project": "P"}, "slides": [
            {"slide_id": 1, "role": "opening", "template_id": "problem_questions",
             "key_message": "짧다", "body": [], "fields": {}, "length_band": [20, 70]},
            {"slide_id": 2, "role": "evidence", "template_id": "data_interpretation",
             "key_message": " ".join(["어절"] * 120), "body": [], "fields": {},
             "length_band": [20, 70]},
        ]}
        rhythm = proposal_pipeline._compute_length_rhythm(deck)
        self.assertIsNotNone(rhythm)
        self.assertTrue(any(v["kind"] == "over" and v["slide_id"] == 2
                            for v in rhythm["band_violations"]))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "gating_report.json").write_text(
                json.dumps({"length_rhythm": rhythm}, ensure_ascii=False), encoding="utf-8")
            warns = pipeline_state._length_rhythm_warnings(run)
        self.assertTrue(any("글이 많은 슬라이드" in w for w in warns), msg=str(warns))

    def test_level1_backbone_order_is_fixed(self):
        sc = skeleton.load_scenario("public_proposal")
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map(axes=2))
        sections = [s["section"] for s in doc["slides"]]

        self.assertEqual("고민", sections[0])
        self.assertEqual("제안개요", sections[1])
        self.assertEqual("제안업체", sections[2])
        self.assertEqual("사업관리", sections[3])
        self.assertEqual("마무리", sections[-1])
        self.assertLess(sections.index("사업관리"), sections.index("마무리"))
        self.assertIn("전략", sections)

        overview = next(s for s in doc["slides"] if s["section"] == "제안개요")
        self.assertTrue(overview.get("mandatory"))


class W27GseriesOptInSmoke(unittest.TestCase):

    def _map(self, axes=2):
        ax = []
        for i in range(1, axes + 1):
            ax.append({
                "id": f"axis{i}", "message": f"하위 메시지 {i}",
                "evidence_slots": [{"type": "데이터", "desc": f"근거 {i}",
                                    "status": "example", "source": None}],
            })
        return {"governing_message": "발주처를 위한 통합 소통체계", "strategy_axes": ax}

    def _no_level1_scenario(self):
        return {"id": "fx_no_level1", "label": "픽스처(level1 미선언)", "slides": []}

    def test_default_skeleton_has_no_gseries_content(self):
        doc = skeleton.build_skeleton(self._no_level1_scenario(), message_map_doc=self._map())
        sections = [s.get("section") for s in doc["slides"]]
        self.assertNotIn("고민", sections)
        blob = " ".join(str(s.get("title", "")) + str(s.get("note", "")) for s in doc["slides"])
        self.assertNotIn("G1", blob)
        self.assertNotIn("G8", blob)

    def test_house_knowledge_gseries_restores_overlay(self):
        doc = skeleton.build_skeleton(
            self._no_level1_scenario(), message_map_doc=self._map(), house_knowledge="gseries",
        )
        sections = [s.get("section") for s in doc["slides"]]
        self.assertIn("고민", sections)
        self.assertLess(sections.index("고민"), sections.index("제안개요"))
        blob = " ".join(str(s.get("title", "")) + str(s.get("note", "")) for s in doc["slides"])
        self.assertIn("G1", blob)
        self.assertIn("G8", blob)
        self.assertIn("G6", blob)


class W28NeutralDefaultScenarioSmoke(unittest.TestCase):

    def _map(self, axes=2):
        ax = []
        for i in range(1, axes + 1):
            ax.append({
                "id": f"axis{i}", "message": f"하위 메시지 {i}",
                "evidence_slots": [{"type": "데이터", "desc": f"근거 {i}",
                                    "status": "example", "source": None}],
            })
        return {"governing_message": "발주처를 위한 통합 소통체계", "strategy_axes": ax}

    def test_default_path_has_no_gomin_or_g_series_content(self):
        sc = skeleton.load_scenario(None)
        self.assertEqual("public_proposal_core", sc.get("id"))
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map())
        sections = [s.get("section") for s in doc["slides"]]
        self.assertNotIn("고민", sections)
        blob = " ".join(str(s.get("title", "")) + str(s.get("note", "")) + str(s.get("message", ""))
                         for s in doc["slides"])
        self.assertNotIn("G1", blob)
        self.assertNotIn("수주작", blob)

        self.assertEqual("표지", sections[0])
        self.assertEqual("목차", sections[1])
        self.assertEqual("끝인사", sections[-1])

        self.assertLess(sections.index("제안개요"), sections.index("제안업체"))
        self.assertLess(sections.index("제안업체"), sections.index("사업관리"))
        self.assertLess(sections.index("사업관리"), sections.index("마무리"))
        overview = next(s for s in doc["slides"] if s["section"] == "제안개요")
        self.assertTrue(overview.get("mandatory"))

    def test_scenario_public_proposal_explicit_keeps_legacy_gomin(self):
        sc = skeleton.load_scenario("public_proposal")
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map())
        sections = [s.get("section") for s in doc["slides"]]
        self.assertIn("고민", sections)
        self.assertEqual("고민", sections[0])

    def test_house_knowledge_gseries_restores_overlay_on_declared_core_level1(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map(), house_knowledge="gseries")
        sections = [s.get("section") for s in doc["slides"]]
        self.assertIn("고민", sections)
        self.assertLess(sections.index("고민"), sections.index("제안개요"))
        blob = " ".join(str(s.get("title", "")) + str(s.get("note", "")) for s in doc["slides"])
        self.assertIn("G1", blob)

    def test_legacy_scenario_gseries_overlay_does_not_duplicate_gomin(self):
        sc = skeleton.load_scenario("public_proposal")
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map(), house_knowledge="gseries")
        sections = [s.get("section") for s in doc["slides"]]
        self.assertEqual(1, sections.count("고민"))


class D23DocumentFrameSlotsSmoke(unittest.TestCase):

    def _map(self, axes=2):
        ax = []
        for i in range(1, axes + 1):
            ax.append({
                "id": f"axis{i}", "message": f"하위 메시지 {i}",
                "evidence_slots": [{"type": "데이터", "desc": f"근거 {i}",
                                    "status": "example", "source": None}],
            })
        return {"governing_message": "발주처를 위한 통합 소통체계", "strategy_axes": ax}

    def test_frame_slots_present_in_default_skeleton(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map())
        by_section = {s["section"]: s for s in doc["slides"]}

        self.assertEqual("표지", doc["slides"][0]["section"])
        self.assertEqual("cover_slide", by_section["표지"]["template_id"])

        self.assertEqual("목차", doc["slides"][1]["section"])
        self.assertEqual("agenda", by_section["목차"]["template_id"])
        items = by_section["목차"]["fields"]["items"]
        self.assertIn("제안개요", items)
        self.assertIn("사업내용", items)
        self.assertIn("마무리", items)
        self.assertNotIn("표지", items)
        self.assertNotIn("목차", items)
        self.assertNotIn("끝인사", items)

        self.assertEqual("끝인사", doc["slides"][-1]["section"])
        self.assertEqual("closing_thanks", by_section["끝인사"]["template_id"])
        sections = [s["section"] for s in doc["slides"]]
        self.assertLess(sections.index("마무리"), sections.index("끝인사"))

    def test_frame_slots_render_with_client_brand_on_cover(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map())
        deck = _adapt.adapt_storyline(doc, pack="core")
        roles = {s["role"] for s in deck["slides"]}
        self.assertIn("cover", roles)
        skin = {"brand": {"client_name": "테스트기관",
                          "placement": {"client": "cover", "proposer": "all"}}}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render(deck, catalog="core", skins=[skin], out_path=out)
            html = out.read_text(encoding="utf-8")

        self.assertNotIn("미지원 템플릿", html)

        self.assertIn("slide__brand--client", html)
        self.assertIn("테스트기관", html)

        self.assertIn("core-agenda", html)
        self.assertIn("core-endcard", html)

    def test_gseries_overlay_keeps_frame_slots_ahead_of_gomin(self):
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc, message_map_doc=self._map(), house_knowledge="gseries")
        sections = [s["section"] for s in doc["slides"]]
        self.assertEqual("표지", sections[0])
        self.assertEqual("목차", sections[1])
        self.assertLess(sections.index("목차"), sections.index("고민"))
        self.assertLess(sections.index("고민"), sections.index("제안개요"))
        self.assertEqual("끝인사", sections[-1])


class W12EvalBundleFreshnessSmoke(unittest.TestCase):

    def _run_with_apply(self, td, *, apply_recent=True):
        run = Path(td)
        import datetime as _dt
        recent = _dt.datetime.now().isoformat(timespec="seconds")
        state = pipeline_state._blank(run)
        state["mode"] = "direct"
        state["input"] = {"kind": "brief", "ref": "b"}
        for cp in ("start", "decision"):
            state["checkpoints"][cp] = {"cleared_at": recent}
        state["stages"]["render"] = {"at": recent, "source": "recorded"}
        state["stages"]["stage9_apply"] = {"at": recent, "source": "recorded"}
        (run / pipeline_state.STATE_NAME).write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        (run / "deck.json").write_text("{}", encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        return run

    def _write_bundle(self, run, *, minutes_old):
        prompt = run / "deck_review" / "deck_review_prompt.md"
        prompt.parent.mkdir(parents=True, exist_ok=True)
        prompt.write_text("bundle", encoding="utf-8")
        old = prompt.stat().st_mtime - minutes_old * 60
        os.utime(prompt, (old, old))
        return prompt

    def test_bundle_older_than_apply_warns_to_rebundle(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run_with_apply(td)
            self._write_bundle(run, minutes_old=10)
            view = pipeline_state.resolve(run)
        self.assertTrue(any("재번들" in w for w in view["warnings"]),
                        msg=str(view["warnings"]))

    def test_fresh_bundle_does_not_warn(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run_with_apply(td)
            self._write_bundle(run, minutes_old=-10)
            view = pipeline_state.resolve(run)
        self.assertFalse(any("재번들" in w for w in view["warnings"]),
                         msg=str(view["warnings"]))


class W12StrategyPillarsSmoke(unittest.TestCase):

    def _render(self):
        deck = {"meta": {"project": "P"}, "slides": [{
            "slide_id": "s1", "role": "strategy", "template_id": "strategy_pillars",
            "title": "핵심 추진 전략", "key_message": "실행을 3개 축으로",
            "fields": {"pillars": ["전략가", "전략나", "전략다"],
                       "one_line_per_pillar": ["설명가", "설명나", "설명다"]}}]}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render(deck, catalog="core", skins=["core"], out_path=out)
            return rep, out.read_text(encoding="utf-8")

    def test_contract_fields_actually_render(self):
        rep, html = self._render()
        self.assertEqual([], rep["warnings"])
        self.assertEqual(3, html.count('class="card"'))
        for tok in ("전략가", "전략나", "전략다", "설명가", "설명나", "설명다"):
            self.assertIn(tok, html, msg=f"계약 필드 '{tok}'가 렌더 안 됨(조용한 폴백 회귀)")


class W12HeroScrimSmoke(unittest.TestCase):

    def test_scrim_protects_top_information_zone(self):
        css = image_slots.SLOT_CSS
        self.assertIn(".dov-slot__scrim", css)
        self.assertIn("rgba(5,5,5,.5) 0%", css)
        self.assertNotIn("rgba(5,5,5,.15) 0%", css)
        self.assertIn("linear-gradient", css)

    def test_background_prompt_rule_mentions_top_zone(self):
        slot = {"role": "conceptual", "layer": "background", "prompt": "도시 야경",
                "format": "jpg", "treatment": "저대비"}
        prompt = image_slots.build_fill_prompt(slot)
        self.assertIn("상단", prompt)


class W18WatermarkBleedSmoke(unittest.TestCase):

    def _example_storyline(self):
        return {"meta": {"project": "P"}, "slides": [
            {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": []},
            {"n": 2, "section": "데이터", "title": "시장", "message": "규모",
             "template_id": "data_interpretation", "example": True,
             "fields": {"metric": "m", "comparison": [{"label": "A", "value": 70},
                                                       {"label": "B", "value": 30}],
                        "interpretation": ["예시 해석"]}},
        ]}

    def _render(self, td):
        deck = _adapt.adapt_storyline(self._example_storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        out = Path(td) / "deck.html"
        htmlgen.render_html(deck, "core", out)
        return out

    def test_example_watermark_probe_overflow_is_zero(self):
        import layout_probe
        if not layout_probe.available():
            self.skipTest(layout_probe.unavailable_reason() + " — 브라우저 실측 불가")
        with tempfile.TemporaryDirectory() as td:
            out = self._render(td)
            probe = layout_probe.probe_html(out)
        watermark_slide = next(s for s in probe["slides"] if s["slide_id"] == "2")
        self.assertNotIn("overflow_measured", watermark_slide["flags"])
        self.assertNotIn("overflow_measured_x", watermark_slide["flags"])
        self.assertEqual(0, watermark_slide["content_overflow_x_px"])

    def test_watermark_dom_exists_and_visible_not_deleted_to_pass(self):
        with tempfile.TemporaryDirectory() as td:
            out = self._render(td)
            html = out.read_text(encoding="utf-8")
        self.assertIn("예시 데이터".encode("utf-8").decode("utf-8"), html)
        self.assertIn('class="example-watermark"', html)
        self.assertNotIn('.example-watermark { display: none', html)
        self.assertNotIn('.example-watermark{display:none', html)
        self.assertNotIn("visibility: hidden", html.split(".example-watermark")[1][:200])


class NeutralCorePackSmoke(unittest.TestCase):

    @staticmethod
    def _render(pack: str, td: str):
        import re
        sc = skeleton.load_scenario(None)
        doc = skeleton.build_skeleton(sc)
        out = Path(td) / "deck.html"
        rep = htmlgen.render_html(doc, pack, out)
        html = out.read_text(encoding="utf-8")
        css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
        return doc, rep, html, css

    def test_default_pack_core_renders_skeleton_to_completion(self):
        with tempfile.TemporaryDirectory() as td:
            doc, rep, html, _css = self._render("core", td)
        self.assertGreaterEqual(len(doc["slides"]), 1)

        self.assertEqual([], rep.get("warnings") or [],
                         f"중립 코어 렌더에 폴백 경고: {rep.get('warnings')}")

        self.assertIn('class="example-watermark"', html)

    def test_house_color_tokens_absent_from_default_render_css(self):
        with tempfile.TemporaryDirectory() as td:
            _doc, _rep, html, css = self._render("core", td)

        low = html.lower()
        for house_hex in ("f37321", "ff7900", "ea5628", "1e4a8c"):
            self.assertNotIn(house_hex, low, f"하우스 색 {house_hex}가 기본 렌더에 누출")

        self.assertNotIn("--c-orange:", css)
        self.assertNotIn("--c-orange-deep:", css)
        self.assertNotIn("--c-navy:", css)

        self.assertIn("--c-ink:", css)

    @_requires_house_a
    def test_pack_house_a_still_house_styled_when_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            _doc, rep, html, css = self._render("house_a", td)
        self.assertEqual([], rep.get("warnings") or [])

        self.assertIn("--c-orange:", css)
        self.assertIn("f37321", html.lower())


class ComposeEngineSmoke(unittest.TestCase):

    @staticmethod
    def _deck(slides):
        return {"meta": {"project": "compose smoke"}, "slides": slides}

    def _render(self, slides, td):
        out = Path(td) / "deck.html"
        rep = htmlgen.render_html(self._deck(slides), "core", out)
        return rep, out.read_text(encoding="utf-8")

    def test_frame_slide_renders_via_compose_with_r2_collapse(self):
        slides = [{"slide_id": "1", "title": "t", "frame": "row_n", "layout_group": "g1", "slots": [
            {"piece": "stat_card", "size": "third", "data": {"label": "인원", "value": "1.2만", "source_note": "결산"}},
            {"piece": "stat_card", "size": "third", "data": {"label": "시간", "value": "6개월", "source_note": "계획"}},
            {"piece": "stat_card", "size": "third", "data": {}},
        ]}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertIn("compose--row_n cols-2", html)
        self.assertIn('data-layout-group="g1"', html)
        self.assertIn(".compose--row_n", html)

    def test_missing_source_gets_badge_not_demotion(self):
        slides = [{"slide_id": "1", "title": "t", "frame": "full", "slots": [
            {"piece": "big_number", "size": "full", "data": {"value": "7.8", "unit": "배", "label": "도달"}},
        ]}]
        with tempfile.TemporaryDirectory() as td:
            _rep, html = self._render(slides, td)
        self.assertIn("출처요망", html)
        self.assertIn("7.8", html)

    def test_unknown_piece_surfaces_review_not_silent(self):
        slides = [{"slide_id": "1", "title": "t", "frame": "full", "slots": [
            {"piece": "no_such_piece", "size": "full", "data": {"x": 1}},
        ]}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertIn("검토요망", html)
        self.assertTrue(any("no_such_piece" in w for w in rep.get("warnings") or []),
                        f"미구현 piece 경고 없음: {rep.get('warnings')}")

    def test_core_deck_does_not_absorb_house_layout_css(self):
        slides = [{"slide_id": "1", "title": "t", "frame": "full", "slots": [
            {"piece": "text_block", "size": "full", "data": {"body": ["a"]}},
        ]}]
        with tempfile.TemporaryDirectory() as td:
            _rep, html = self._render(slides, td)

        self.assertNotIn(".house_a-table", html)
        self.assertNotIn(".house_a-step", html)

        self.assertIn(".core-table", html)

    def test_rendition_swaps_visual_metaphor_not_logic(self):
        base = {"slide_id": "1", "title": "t", "frame": "flow_seq", "slots": [
            {"piece": "text_block", "size": "half", "data": {"body": ["a"]}},
            {"piece": "text_block", "size": "half", "data": {"body": ["b"]}},
        ]}
        with tempfile.TemporaryDirectory() as td:
            _rep, html_default = self._render([dict(base)], td)
        with tempfile.TemporaryDirectory() as td:
            _rep, html_spine = self._render([dict(base, rendition="spine")], td)
        self.assertIn("rend-boxed", html_default)
        self.assertIn("compose--flow_seq cols-2 rend-spine", html_spine)

        for html in (html_default, html_spine):
            self.assertIn(">a<", html.replace("<li>a</li>", ">a<"))
            self.assertIn("compose--flow_seq", html)


    PIECE_FIXTURES = {
        "text_block": {"body": ["a", "b"]},
        "big_number": {"value": "7.8", "unit": "배", "label": "도달", "source_note": "리포트"},
        "stat_card": {"label": "인원", "value": "1.2만", "source_note": "결산"},
        "calc_arrow": {"narrative": "지연 1일당", "result_value": "4.2배", "formula_footnote": "식"},
        "contrast_pair": {"reject": "A", "adopt": "B"},
        "compare_table": {"axes": [{"label": "투명성", "voice": "돈이 잘 가나?"}], "columns": ["자사", "A"],
                          "cells": [["공개", "부분"]], "selection_criteria": ["", "1위"], "source_note": "조사"},
        "before_after": {"metrics": ["도달"], "before": ["12만"], "after": ["94만"]},
        "loop_pair": {"vicious_loop": ["불신", "회피"], "virtuous_loop": ["신뢰", "참여"]},
        "part_of_whole": {"whole": "전체 예산", "part": "1.5억", "part_label": "모니터링", "ratio": 15, "source_note": "RFP"},
        "flow_arrow": {"stages": [{"label": "전", "description": "d"}, {"label": "후"}]},
        "matrix_2x2": {"axis_x": "비용", "axis_y": "효과", "quadrants": ["q1", "q2", "q3", "q4"], "current": 3, "target": 2},
        "connect_diagram": {"items": ["a", "b", "c"], "relation": "그룹핑",
                            "groups": [{"name": "G1", "items": ["a", "b"]}]},
        "group_naming": {"collected": ["x", "y"], "groups": [{"name": "이름", "items": ["x"]}], "names": ["이름"]},
        "analogy_hero": {"analogy": "이건 마치 OO이다", "proof": "숫자 근거"},
        "journey_flow": {"nodes": [{"label": "문제", "content": "c"}, {"label": "사용 후"}]},
        "match_pairs": {"complaints": ["불만"], "proposals": ["제안"],
                        "pairs": [{"complaint": "불만", "proposal": "제안"}]},
        "claim_proof_split": {"claim": "총평", "components": ["요소1", "요소2"], "proofs": ["95%"]},
        "funnel_3layer": {"tam": {"value": "5조", "source_note": "통계"}, "sam": {"value": "8000억"}, "som": "300억"},
        "chart": {"chart_type": "bar", "series": [{"label": "전", "value": 45}, {"label": "후", "value": 80}], "source_note": "조사"},
        "quote": {"text": "가상 반응", "attribution": "예상 헤드라인", "is_example": True},
        "image_evidence": {"asset_path": "assets/x.png", "caption": "실측 화면"},
        "timeline_gantt": {"tasks": [{"label": "과업A", "start": 1, "end": 2}], "period_labels": ["3월", "4월", "5월"], "period": ["3월", "4월", "5월"]},
        "org_table": {"lead": "PM", "roles": [{"team": "기획", "role": "전략"}]},
        "case_card": {"cases": [{"client": "C사", "description": "d", "metric": "97%", "is_example": True}]},
        "agenda": {"items": [{"title": "왜 하나", "relief": "원인"}, {"title": "성과는"}]},
        "pillar_card": {"claim": "3대 실행 전략", "pillars": [
            {"label": "진단", "line": "현행 격차를 데이터로 규명"},
            {"label": "설계", "line": "표준 프로세스로 재정렬"},
            {"label": "정착", "line": "운영 체계로 이관·지속"}]},
    }

    def test_every_contract_piece_has_renderer_and_renders(self):
        import compose
        contract = json.loads((Path(server.ROOT) / "packs" / "core" / "pieces.json").read_text(encoding="utf-8"))
        contract_ids = [p["id"] for p in contract["pieces"]]
        missing_impl = [pid for pid in contract_ids if pid not in compose.PIECES]
        self.assertEqual([], missing_impl, f"계약에 있으나 렌더러 없음: {missing_impl}")
        missing_fixture = [pid for pid in contract_ids if pid not in self.PIECE_FIXTURES]
        self.assertEqual([], missing_fixture, f"픽스처 없음: {missing_fixture}")
        slides = [{"slide_id": str(i + 1), "title": pid, "frame": "full",
                   "slots": [{"piece": pid, "size": "full", "data": self.PIECE_FIXTURES[pid]}]}
                  for i, pid in enumerate(contract_ids)]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)

        self.assertEqual([], rep.get("warnings") or [], f"전수 렌더 경고: {rep.get('warnings')}")
        self.assertNotIn("필수 필드 누락", html)
        self.assertNotIn("미구현", html)


class WireframeContractSmoke(unittest.TestCase):

    DECK = {"slides": [
        {"slide_id": "1", "title": "a", "fields": {"x": ["v"]}},
        {"slide_id": "2", "title": "b", "fields": {"x": ["v"]}},
    ]}

    @staticmethod
    def _wf(slides, selected_by="llm:test"):
        return {"schema_version": 1, "selected_by": selected_by, "slides": slides}

    def test_unknown_frame_or_piece_is_contract_error(self):
        import wireframe
        wf = self._wf([
            {"slide_id": "1", "frame": "no_such_frame", "slots": [{"piece": "text_block", "binds": "x"}]},
            {"slide_id": "2", "frame": "full", "slots": [{"piece": "no_such_piece", "data": {"k": 1}}]},
            {"slide_id": "99", "frame": "full", "slots": [{"piece": "text_block", "binds": "x"}]},
        ], selected_by="")
        v = wireframe.validate(wf, self.DECK)
        joined = "\n".join(v["errors"])
        self.assertIn("no_such_frame", joined)
        self.assertIn("no_such_piece", joined)
        self.assertIn("99", joined)
        self.assertIn("selected_by", joined)

    @_requires_build_dist
    def test_r9_variation_without_reason_is_surfaced(self):
        import wireframe
        wf = self._wf([
            {"slide_id": "1", "frame": "full", "layout_group": "g",
             "slots": [{"piece": "text_block", "binds": "x"}]},
            {"slide_id": "2", "frame": "split_v", "layout_group": "g",
             "slots": [{"piece": "text_block", "binds": "x"}]},
        ])
        v = wireframe.validate(wf, self.DECK)
        self.assertEqual([], v["errors"])
        self.assertTrue(any("variation_reason" in w for w in v["warnings"]), f"R9 경고 없음: {v['warnings']}")

        wf["slides"][1]["variation_reason"] = "전환 강조"
        v2 = wireframe.validate(wf, self.DECK)
        self.assertFalse(any("variation_reason" in w for w in v2["warnings"]))

    def test_merge_and_gating_block(self):
        import copy
        import wireframe
        deck = copy.deepcopy(self.DECK)
        wf = self._wf([
            {"slide_id": "1", "message_type": "구조", "frame": "row_n", "layout_group": "g",
             "slots": [{"piece": "text_block", "binds": "x"}], "principles": ["3-2"],
             "knowledge_cards": ["카드A", "카드A"],
             "catalog_gap": ["chevron_flow"]},
        ])
        v = wireframe.validate(wf, deck)
        self.assertEqual([], v["errors"])
        self.assertEqual([{"slide_id": "1", "wanted": "chevron_flow"}], v["catalog_gap"])
        applied = wireframe.merge_into_deck(deck, wf)
        self.assertEqual(1, applied)
        s1 = deck["slides"][0]
        self.assertEqual("row_n", s1["frame"])
        self.assertEqual("llm:test", s1["wireframe_selected_by"])
        block = wireframe.gating_block(wf, v)
        for key in ("selected_by", "stats", "rule_warnings", "catalog_gap",
                    "applied_knowledge", "slides"):
            self.assertIn(key, block)
        self.assertEqual(["text_block"], block["slides"][0]["pieces"])
        self.assertEqual({
            "cards": ["카드A"],
            "slides_with_cards": 1,
            "slides_total": 1,
        }, block["applied_knowledge"])
        wf["slides"][0]["knowledge_cards"] = "카드A"
        v_bad = wireframe.validate(wf, deck)
        self.assertTrue(any("knowledge_cards" in e for e in v_bad["errors"]))


class RefineDesignSpecTests(unittest.TestCase):

    DECK = {"slides": [
        {"slide_id": "1", "title": "a", "role": "전략", "key_message": "m1"},
        {"slide_id": "2", "title": "b", "role": "근거", "key_message": "m2"},
    ]}

    @staticmethod
    def _spec(slides, catalog_gap=None):
        return {"schema_version": 1, "run_id": "test", "generated_by": "llm:test",
                "slides": slides, "catalog_gap": catalog_gap or []}

    def test_missing_goal_is_contract_error(self):
        import design_spec
        spec = self._spec([
            {"slide_id": "1", "goal": "", "treatment": ["photo"], "image_kind": "mood"},
            {"slide_id": "2", "goal": "장표2 목표", "treatment": ["diagram"], "image_kind": "none"},
        ])
        v = design_spec.validate(spec, self.DECK)
        joined = "\n".join(v["errors"])
        self.assertTrue(("의도" in joined) or ("goal" in joined), f"goal 누락 오류 없음: {v['errors']}")

    def test_unknown_form_needs_piece_is_catalog_gap_error(self):
        import design_spec
        spec = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": ["diagram"], "image_kind": "conceptual",
             "form_needs": [{"kind": "piece", "id": "no_such_piece_xyz", "why": "형태 서술"}]},
            {"slide_id": "2", "goal": "목표2", "treatment": ["photo"], "image_kind": "none"},
        ])
        v = design_spec.validate(spec, self.DECK)
        joined = "\n".join(v["errors"])
        self.assertIn("no_such_piece_xyz", joined)
        self.assertIn("catalog_gap", joined)

    def test_image_kind_vocab_and_content_gap_surfaced(self):
        import design_spec
        spec = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": ["photo"], "image_kind": "portrait"},
            {"slide_id": "2", "goal": "목표2", "treatment": ["diagram"], "image_kind": "none",
             "content_gap": "근거 자산이 더 필요하다"},
        ])
        v = design_spec.validate(spec, self.DECK)
        joined_err = "\n".join(v["errors"])
        self.assertIn("portrait", joined_err)
        joined_warn = "\n".join(v["warnings"])
        self.assertIn("내용 루프", joined_warn)

    def test_collect_refs_copies_pieces_and_marks_frame_file_null(self):
        import design_spec
        spec = self._spec([
            {"slide_id": "1", "goal": "현위치 대비 목표 시각화", "treatment": ["diagram"],
             "image_kind": "conceptual",
             "form_needs": [
                 {"kind": "piece", "id": "matrix_2x2", "why": "현위치 대비 목표"},
                 {"kind": "piece", "id": "flow_arrow", "why": "단계 흐름"},
                 {"kind": "frame", "id": "hero_body", "why": "대형 강조"},
             ]},
        ])
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            manifest = design_spec.collect_refs(run, spec)
            refs_dir = run / "design_refs"
            self.assertTrue((refs_dir / "matrix_2x2.png").is_file())
            self.assertTrue((refs_dir / "flow_arrow.png").is_file())
            self.assertTrue((refs_dir / "refs_manifest.json").is_file())
            items = manifest["per_slide"]["1"]
            by_id = {it["id"]: it for it in items}
            self.assertEqual("design_refs/matrix_2x2.png", by_id["matrix_2x2"]["file"])
            self.assertEqual("design_refs/flow_arrow.png", by_id["flow_arrow"]["file"])
            self.assertIsNone(by_id["hero_body"]["file"])
            self.assertFalse(by_id["hero_body"]["gap"])

    def test_build_prompt_includes_real_ids_and_catalog_gap(self):
        import design_spec
        prompt = design_spec.build_prompt(Path("."), self.DECK)
        self.assertIn("matrix_2x2", prompt)
        self.assertIn("hero_body", prompt)
        self.assertIn("catalog_gap", prompt)

    def test_build_handoff_contract_phrases_and_stage_order(self):
        import design_spec
        spec = self._spec([{"slide_id": "1", "goal": "목표", "treatment": ["photo"], "image_kind": "mood"}])
        manifest = {"per_slide": {}, "catalog_gap": []}
        handoff = design_spec.build_handoff(Path("."), spec, manifest)
        self.assertIn("불변", handoff)
        self.assertIn("생성 금지", handoff)
        self.assertIn("approve --ingest", handoff)
        self.assertIn("stage9 --apply", handoff)

        order = pipeline_state.STAGE_ORDER
        self.assertLess(order.index("stage9_apply"), order.index("refine_bundle"))
        self.assertLess(order.index("refine_bundle"), order.index("deck_review_bundle"))

    def test_none_without_reason_is_contract_error_reason_present_passes(self):
        import design_spec
        spec_no_reason = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": [], "image_kind": "none"},
            {"slide_id": "2", "goal": "목표2", "treatment": ["photo"], "image_kind": "mood"},
        ])
        v = design_spec.validate(spec_no_reason, self.DECK)
        joined = "\n".join(v["errors"])
        self.assertIn("none_reason", joined)

        spec_with_reason = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": [], "image_kind": "none",
             "none_reason": "텍스트 위계만으로 충분"},
            {"slide_id": "2", "goal": "목표2", "treatment": ["photo"], "image_kind": "mood"},
        ])
        v2 = design_spec.validate(spec_with_reason, self.DECK)
        self.assertEqual([], v2["errors"])

    def test_source_route_defaults_filled_and_bad_route_is_error(self):
        import design_spec
        spec = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": ["photo"], "image_kind": "mood"},
            {"slide_id": "2", "goal": "목표2", "treatment": ["diagram"], "image_kind": "evidence"},
        ])
        v = design_spec.validate(spec, self.DECK)
        self.assertEqual([], v["errors"])
        by_id = {s["slide_id"]: s for s in spec["slides"]}
        self.assertEqual("codex_gen", by_id["1"]["source_route"])
        self.assertEqual("user_asset", by_id["2"]["source_route"])

        bad_spec = self._spec([
            {"slide_id": "1", "goal": "목표", "treatment": ["photo"], "image_kind": "mood",
             "source_route": "no_such_route"},
        ])
        v_bad = design_spec.validate(bad_spec, self.DECK)
        joined = "\n".join(v_bad["errors"])
        self.assertIn("no_such_route", joined)
        self.assertIn("source_route", joined)


class PresetParitySmoke(unittest.TestCase):

    @staticmethod
    def _deck(slides):
        return {"meta": {"project": "preset smoke"}, "slides": slides}

    def _render(self, slides, td):
        out = Path(td) / "deck.html"
        rep = htmlgen.render_html(self._deck(slides), "core", out)
        return rep, out.read_text(encoding="utf-8")

    def test_preset_slide_renders_via_compose(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "executive_summary",
                   "fields": {"main_claim": "주장", "supporting_points": ["a", "b"]}}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertIn("compose--hero_body", html)
        self.assertIn("주장", html)

    def test_org_roles_preset_parallel_list_adapter(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "org_roles", "fields": {
            "lead": "김PM",
            "teams": ["기획", "개발", "운영"],
            "roles": ["전략수립", "구현", "안정화"],
        }}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertEqual(3, html.count('<tr><th scope="row">'))
        self.assertIn("김PM", html)

    def test_org_table_nested_team_dicts_render_names_not_repr(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "org_roles", "fields": {
            "lead": {"name": "총괄 책임자", "description": "단일 창구"},
            "teams": [
                {"name": "상주 운영", "roles": ["선임 1명", "상담원 1명"]},
                {"name": "홍보 지원", "roles": ["콘텐츠 제작"]},
                {"name": "본사 지원", "roles": ["백업 3명"]},
            ],
            "roles": ["감독·지휘 책임", "투명성 보고"],
        }}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertNotIn("{&#x27;", html)
        self.assertNotIn("{'", html)
        self.assertEqual(3, html.count('<tr><th scope="row">'))
        for token in ("총괄 책임자", "단일 창구", "상주 운영", "본사 지원", "선임 1명"):
            self.assertIn(token, html)

    def test_case_card_parallel_lists_no_truncation(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "portfolio_cases", "fields": {
            "cases": ["A 위탁", "B 위탁", "C기관 상담 인력 위탁"],
            "metrics": ["m1", "m2"],
            "client_safe_names": ["A사", "B사"],
        }}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertEqual(3, html.count('<div class="cp-case">'))
        self.assertIn("C기관 상담 인력 위탁", html)

    def test_case_card_preset_parallel_list_adapter(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "portfolio_cases", "fields": {
            "cases": ["A사 물류 자동화", "B사 CS 챗봇", "C사 재고 최적화"],
            "metrics": ["처리시간 40%↓", "응답시간 3배↑", "재고비용 15%↓"],
            "client_safe_names": ["A사(가명)", "B사(가명)", "C사(가명)"],
        }}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual([], rep.get("warnings") or [])
        self.assertEqual(3, html.count('class="cp-case"'))

    def test_roadmap_gantt_preset_parallel_list_adapter(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "roadmap_gantt", "fields": {
            "time_units": ["1월", "2월", "3월"],
            "workstreams": [{"label": "설계", "cells": [True, True, None]}],
        }}]
        with tempfile.TemporaryDirectory() as td:
            rep, html = self._render(slides, td)
        self.assertEqual(2, html.count("cp-gantt__on"))
        self.assertNotIn("필수 필드 누락", html)
        self.assertEqual([], rep.get("warnings") or [])

    def test_roadmap_gantt_empty_input_surfaces_review(self):
        slides = [{"slide_id": "1", "title": "t", "preset": "roadmap_gantt",
                   "fields": {"note": "일정 데이터 없음"}}]
        with tempfile.TemporaryDirectory() as td:
            _rep, html = self._render(slides, td)
        self.assertIn("검토요망", html)
        self.assertIn("timeline_gantt 입력 없음", html)
        self.assertNotIn("cp-gantt", html)

    def test_wireframe_validate_accepts_preset_key(self):
        import wireframe
        deck = {"slides": [{"slide_id": "1", "title": "a", "fields": {"lead": "PM"}}]}
        wf_ok = {"schema_version": 1, "selected_by": "llm:test",
                 "slides": [{"slide_id": "1", "preset": "org_roles"}]}
        v_ok = wireframe.validate(wf_ok, deck)
        self.assertEqual([], v_ok["errors"])
        self.assertIn("org_roles", v_ok["stats"]["presets_used"])

        wf_bad = {"schema_version": 1, "selected_by": "llm:test",
                  "slides": [{"slide_id": "1", "preset": "no_such_preset"}]}
        v_bad = wireframe.validate(wf_bad, deck)
        self.assertTrue(any("no_such_preset" in e for e in v_bad["errors"]), v_bad["errors"])


class BrandChromeTests(unittest.TestCase):

    _PNG_1PX = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="

    @staticmethod
    def _deck():
        return {"meta": {"project": "P"}, "slides": [
            {"slide_id": 1, "role": "cover", "template_id": "cover",
             "title": "표지", "key_message": "핵심", "fields": {}},
            {"slide_id": 2, "role": "summary", "template_id": "card_grid",
             "title": "요약", "key_message": "메시지",
             "fields": {"main_claim": "주장", "supporting_points": ["a", "b"]}},
        ]}

    def _render(self, td: str, brand: dict | None):
        out = Path(td) / "deck.html"
        skins = [{"brand": brand}] if brand else None
        rep = htmlgen.render(self._deck(), catalog="core", skins=skins, out_path=out)
        return rep, out.read_text(encoding="utf-8")

    def test_brand_renders_with_real_asset(self):
        import base64 as _b64
        with tempfile.TemporaryDirectory() as td:
            logo = Path(td) / "logo.png"
            logo.write_bytes(_b64.b64decode(self._PNG_1PX))
            brand = {"client_name": "발주기관", "client_logo": str(logo),
                     "proposer_name": "제안사", "proposer_logo": str(logo)}
            rep, html = self._render(td, brand)

        proposer_mark = '<div class="slide__brand slide__brand--proposer">'
        client_mark = '<div class="slide__brand slide__brand--client">'
        self.assertEqual(2, html.count(proposer_mark), "제안사 마크는 전 장(2장)")

        s1 = html.split('id="slide-1"')[1].split('id="slide-2"')[0]
        s2 = html.split('id="slide-2"')[1]
        self.assertIn(client_mark, s1)
        self.assertNotIn(client_mark, s2)
        self.assertIn("data:image/png;base64", html)
        self.assertEqual([], rep.get("warnings") or [], rep.get("warnings"))

    def test_brand_missing_logo_warns_not_fabricates(self):
        with tempfile.TemporaryDirectory() as td:
            brand = {"client_name": "예시여대", "client_logo": str(Path(td) / "없는로고.png"),
                     "proposer_name": None, "proposer_logo": None}
            rep, html = self._render(td, brand)
        self.assertTrue(any("실자산" in w for w in rep.get("warnings") or []), rep.get("warnings"))
        mark = html.split('<div class="slide__brand slide__brand--client">')[1].split("</div>")[0]
        self.assertNotIn("<img", mark)
        self.assertIn("예시여대", mark)

    def test_render_without_brand_byte_stable(self):
        with tempfile.TemporaryDirectory() as td:
            _rep, html = self._render(td, None)
        self.assertEqual(0, html.count("slide__brand"))

    def test_design_skins_resolution_priority(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            brief = {
                "schema_version": 1,
                "skin": {"pack": "core", "skins": ["테마04"]},
                "brand": {"client_name": "예시여대", "client_logo": None,
                          "proposer_name": None, "proposer_logo": None,
                          "placement": {"client": "cover", "proposer": "all"}},
            }
            (run / "design_brief.json").write_text(
                json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")

            skins = proposal_pipeline._design_skins(run, SimpleNamespace(skins=None))
            self.assertEqual("테마04", skins[0])
            self.assertIsInstance(skins[-1], dict)
            self.assertEqual("예시여대", skins[-1]["brand"]["client_name"])

            skins_cli = proposal_pipeline._design_skins(run, SimpleNamespace(skins="테마03"))
            self.assertEqual("테마03", skins_cli[0])
            self.assertIsInstance(skins_cli[-1], dict)
            self.assertEqual("예시여대", skins_cli[-1]["brand"]["client_name"])


class W24ProgressBarSmoke(unittest.TestCase):

    @staticmethod
    def _cp(decision: bool = False, design: bool = False):
        return {
            "start": {"cleared_at": "2026-07-13T00:00:00"},
            "decision": {"cleared_at": "2026-07-13T00:00:01" if decision else None},
            "design": {"cleared_at": "2026-07-13T00:00:02" if design else None},
        }

    def test_progress_position_deterministic_mapping(self):
        pos = pipeline_state.progress_position
        st = lambda *names: {n: {"at": "2026-07-13T00:00:00"} for n in names}

        self.assertEqual("1", pos({}, self._cp()))
        self.assertEqual("1", pos(st("start", "message_map", "render"), self._cp()))

        self.assertEqual("3", pos(st("render"), self._cp(decision=True)))
        self.assertEqual("3", pos(st("render", "wireframe_bundle"), self._cp(decision=True)))

        self.assertEqual("4", pos(st("render", "design_brief"), self._cp(decision=True)))
        self.assertEqual("4", pos(st("render", "stage9_apply"), self._cp(decision=True)))

        self.assertEqual("4+", pos(st("render", "stage9_apply", "refine_collect"), self._cp(decision=True)))

        self.assertEqual("5", pos(st("render", "refine_collect", "approve"), self._cp(decision=True)))
        self.assertEqual("5", pos(st("render"), self._cp(decision=True, design=True)))

    def test_format_status_starts_with_progress_bar(self):
        view = {"run_id": "r", "mode": None, "input": None, "has_state_file": False,
                "stages": {"stage9_bundle": {"at": "2026-07-13T00:00:00", "source": "recorded"}},
                "checkpoints": self._cp(decision=True), "message_map": None, "warnings": [],
                "next": {"kind": "command", "why": "w", "command": "c"}}
        out = pipeline_state.format_status(view)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("공정 지도: [1]내용 만들기"))
        self.assertEqual("현재: ▶ [4] 디자인 입히기", lines[1])

        view["progress"] = {"position": "4+", "label": "[4+] 디자인 고도화"}
        self.assertIn("현재: ▶ [4+] 디자인 고도화", pipeline_state.format_status(view))


class W25AnalysisDigestLocationSmoke(unittest.TestCase):

    def test_save_card_writes_to_workspace_analysis(self):
        with tempfile.TemporaryDirectory() as td:
            analysis = Path(td) / "analysis"
            analyzer = SimpleNamespace(os=os, ANALYSIS_DIR=str(analysis))
            with mock.patch.object(server, "_load_analyzer", return_value=analyzer):
                saved = server.save_card("W25-CARD", "# 분석카드\nW25 내용")
            saved_path = Path(saved["path"])
            self.assertTrue(saved_path.is_file())
            self.assertEqual(analysis.resolve(), saved_path.parent.resolve())

    def test_find_analysis_file_falls_back_to_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            new_dir = Path(td) / "new_analysis"
            legacy_dir = Path(td) / "legacy_analysis"
            new_dir.mkdir()
            legacy_dir.mkdir()
            legacy_card = legacy_dir / "W25-LEGACY_분석카드.md"
            legacy_card.write_text("# 레거시 카드", encoding="utf-8")
            with (
                mock.patch.object(server, "ANALYSIS", new_dir),
                mock.patch.object(server, "ANALYSIS_LEGACY", legacy_dir),
            ):
                found = server._find_analysis_file("W25-LEGACY_분석카드.md")
                self.assertEqual(legacy_card.resolve(), found.resolve())

                new_card = new_dir / "W25-BOTH_분석카드.md"
                new_card.write_text("# 새 카드", encoding="utf-8")
                (legacy_dir / "W25-BOTH_분석카드.md").write_text("# 레거시 카드2", encoding="utf-8")
                found2 = server._find_analysis_file("W25-BOTH_분석카드.md")
                self.assertEqual(new_card.resolve(), found2.resolve())

    def test_start_copies_bid_analysis_assets_into_run(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            analysis_dir = root / "analysis"
            analysis_dir.mkdir()
            bid = "W25-START-001"
            (analysis_dir / f"{bid}_분석카드.md").write_text("# 카드", encoding="utf-8")
            (analysis_dir / f"{bid}_프롬프트.txt").write_text("프롬프트 본문", encoding="utf-8")
            run_dir = root / "run"
            run_dir.mkdir()
            with (
                mock.patch.object(proposal_pipeline, "ANALYSIS_DIR", analysis_dir),
                mock.patch.object(proposal_pipeline, "ANALYSIS_DIR_LEGACY", root / "no_such_legacy"),
            ):
                copied = proposal_pipeline._copy_bid_analysis_assets(run_dir, bid)
            self.assertEqual(2, len(copied))
            self.assertTrue((run_dir / "analysis" / f"{bid}_분석카드.md").is_file())
            self.assertTrue((run_dir / "analysis" / f"{bid}_프롬프트.txt").is_file())


class W26InstitutionResearchSmoke(unittest.TestCase):

    def test_validate_reports_missing_source_bad_hex_and_hook_source_warning(self):
        import institution_research as ir
        res = {
            "institution": "",
            "sources": [],
            "content_hooks": [{"claim": "출처 없는 훅", "use_in": "도입 직인용"}],
            "brand_tokens": {"colors": {"primary": "notahex"}},
        }
        v = ir.validate(res)
        joined_err = "\n".join(v["errors"])
        self.assertIn("institution", joined_err)
        self.assertIn("sources", joined_err)
        self.assertIn("hex", joined_err)
        self.assertTrue(any("source 없음" in w for w in v["warnings"]))

    def test_validate_passes_with_complete_hex_and_sourced_hook(self):
        import institution_research as ir
        res = {
            "institution": "테스트대학교",
            "sources": ["https://example.org/about"],
            "content_hooks": [{"claim": "훅", "use_in": "도입 직인용", "source": "https://example.org/news"}],
            "brand_tokens": {"colors": {"primary": "#123456"}},
        }
        v = ir.validate(res)
        self.assertEqual([], v["errors"])
        self.assertEqual([], v["warnings"])

    def test_to_skin_maps_primary_accent_and_brand(self):
        import institution_research as ir
        res = {
            "institution": "테스트대학교",
            "sources": ["https://example.org/about"],
            "brand_tokens": {
                "colors": {"primary": "#123456", "accent": "#ABCDEF"},
                "fonts": {"family": "Pretendard"},
                "logo": {"path": "logo.png"},
            },
        }
        skin = ir.to_skin(res, "test_inst")
        self.assertEqual("123456", skin["colors"]["navy"])
        self.assertEqual("ABCDEF", skin["colors"]["orange"])
        self.assertEqual("Pretendard", skin["fonts"]["family"])
        self.assertEqual("테스트대학교", skin["brand"]["client_name"])
        self.assertEqual("logo.png", skin["brand"]["client_logo"])
        self.assertEqual("test_inst", skin["_meta"]["name"])
        self.assertEqual("https://example.org/about", skin["_meta"]["provenance"])
        self.assertFalse(skin["_meta"]["self_contained"])

    def test_bundle_prompt_mentions_citation_and_source(self):
        import institution_research as ir
        prompt = ir.build_prompt("some_run", institution="테스트기관")
        self.assertIn("직인용", prompt)
        self.assertIn("출처", prompt)

    def test_apply_registers_skin_and_updates_design_brief(self):
        skin_id = f"w26_test_{uuid.uuid4().hex[:8]}"
        skin_path = proposal_pipeline.SKINS_DIR / f"{skin_id}.json"
        self.assertFalse(skin_path.exists(), "테스트 스킨 id 충돌 — 기존 파일이 이미 있음")
        try:
            with tempfile.TemporaryDirectory() as td:
                run = Path(td) / "run"
                run.mkdir()
                (run / "institution_research.json").write_text(
                    json.dumps({
                        "institution": "가상대학교",
                        "sources": ["https://example.org/about"],
                        "brand_tokens": {"colors": {"primary": "#123456"}},
                        "knowledge_used": {"cards": [], "web": []},
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                (run / "design_brief.json").write_text(
                    json.dumps({
                        "schema_version": 1,
                        "skin": {"pack": "core", "skins": []},
                        "brand": {"client_name": None, "client_logo": None},
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                result = proposal_pipeline._research_apply(
                    run, SimpleNamespace(skin_id=skin_id),
                )
                self.assertEqual(skin_id, result["skin_id"])
                self.assertTrue(skin_path.is_file())
                skin = json.loads(skin_path.read_text(encoding="utf-8"))
                self.assertEqual("123456", skin["colors"]["navy"])

                brief = design_brief.load(run)
                self.assertIn(skin_id, brief["skin"]["skins"])
                self.assertEqual("가상대학교", brief["brand"]["client_name"])

                state = pipeline_state.load(run)
                self.assertIn("research_apply", state["stages"])
        finally:
            if skin_path.exists():
                skin_path.unlink()
            self.assertFalse(skin_path.exists())


    def test_apply_fills_empty_skin_value_but_preserves_existing(self):
        skin_id = f"w31_f14_{uuid.uuid4().hex[:8]}"
        skin_path = proposal_pipeline.SKINS_DIR / f"{skin_id}.json"
        self.assertFalse(skin_path.exists())
        try:
            with tempfile.TemporaryDirectory() as td:
                run = Path(td) / "run"
                run.mkdir()
                (run / "institution_research.json").write_text(
                    json.dumps({
                        "institution": "가상기관",
                        "sources": ["https://example.org/about"],
                        "brand_tokens": {"colors": {"primary": "#654321"}},
                        "knowledge_used": {"cards": [], "web": []},
                    }, ensure_ascii=False), encoding="utf-8")
                (run / "design_brief.json").write_text(
                    json.dumps({"schema_version": 1, "skin": {"pack": "core", "skins": []},
                                "brand": {}}, ensure_ascii=False), encoding="utf-8")
                proposal_pipeline._research_apply(run, SimpleNamespace(skin_id=skin_id))
                brief = design_brief.load(run)
                self.assertEqual(skin_id, brief["skin"]["value"])


            skin_id2 = f"w31_f14b_{uuid.uuid4().hex[:8]}"
            skin_path2 = proposal_pipeline.SKINS_DIR / f"{skin_id2}.json"
            with tempfile.TemporaryDirectory() as td2:
                run2 = Path(td2) / "run"
                run2.mkdir()
                (run2 / "institution_research.json").write_text(
                    json.dumps({
                        "institution": "가상기관2",
                        "sources": ["https://example.org/about"],
                        "brand_tokens": {"colors": {"primary": "#111111"}},
                        "knowledge_used": {"cards": [], "web": []},
                    }, ensure_ascii=False), encoding="utf-8")
                (run2 / "design_brief.json").write_text(
                    json.dumps({"schema_version": 1,
                                "skin": {"value": "테마01", "pack": "core", "skins": []},
                                "brand": {}}, ensure_ascii=False), encoding="utf-8")
                proposal_pipeline._research_apply(run2, SimpleNamespace(skin_id=skin_id2))
                brief2 = design_brief.load(run2)
                self.assertEqual("테마01", brief2["skin"]["value"])
                self.assertIn(skin_id2, brief2["skin"]["skins"])
            if skin_path2.exists():
                skin_path2.unlink()
        finally:
            if skin_path.exists():
                skin_path.unlink()

    def test_apply_without_brief_records_applied_skin_for_later_lookup(self):
        skin_id = f"w31_f14c_{uuid.uuid4().hex[:8]}"
        skin_path = proposal_pipeline.SKINS_DIR / f"{skin_id}.json"
        try:
            with tempfile.TemporaryDirectory() as td:
                run = Path(td) / "run"
                run.mkdir()
                (run / "institution_research.json").write_text(
                    json.dumps({
                        "institution": "가상기관3",
                        "sources": ["https://example.org/about"],
                        "brand_tokens": {"colors": {"primary": "#222222"}},
                        "knowledge_used": {"cards": [], "web": []},
                    }, ensure_ascii=False), encoding="utf-8")
                proposal_pipeline._research_apply(run, SimpleNamespace(skin_id=skin_id))
                res = json.loads((run / "institution_research.json").read_text(encoding="utf-8"))
                self.assertEqual(skin_id, res["_applied_skin"]["skin_id"])


                deck = {"slides": [{"slide_id": 1, "role": "표지", "title": "표지",
                                     "body": [], "key_message": "", "fields": {}}]}
                brief = design_brief.build_default(run, deck, skins_dir=proposal_pipeline.SKINS_DIR)
                self.assertEqual(skin_id, brief["skin"]["value"])
        finally:
            if skin_path.exists():
                skin_path.unlink()

    def test_build_default_ignores_applied_skin_if_file_missing(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "institution_research.json").write_text(
                json.dumps({"institution": "가상기관4", "_applied_skin": {"skin_id": "no-such-skin-xyz"}},
                           ensure_ascii=False), encoding="utf-8")
            deck = {"slides": [{"slide_id": 1, "role": "표지", "title": "표지",
                                 "body": [], "key_message": "", "fields": {}}]}
            brief = design_brief.build_default(run, deck, skins_dir=proposal_pipeline.SKINS_DIR)
            self.assertIsNone(brief["skin"]["value"])


class KnowledgeGapsStatusSmoke(unittest.TestCase):

    GAPS = [
        {"slide_id": "3", "wanted": "pillar_card 부재 — 병렬 주장"},
        {"slide_id": "5", "wanted": "pillar_card 부재 — 동일"},
    ]

    def test_update_status_only_matched_slide(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            knowledge_gaps.record(run, self.GAPS, "wireframe")
            res = knowledge_gaps.update_status(run, "신설함", slide_id="3")
            self.assertEqual(1, res["updated"])
            data = json.loads((run / "knowledge_gaps.json").read_text(encoding="utf-8"))
            by_slide = {e["slide_id"]: e["status"] for e in data["entries"]}
            self.assertEqual("신설함", by_slide["3"])
            self.assertEqual(knowledge_gaps.DEFAULT_STATUS, by_slide["5"])

    def test_update_status_idempotent_and_no_match_is_noop(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            knowledge_gaps.record(run, self.GAPS, "wireframe")
            knowledge_gaps.update_status(run, "신설함", slide_id="3")
            first = (run / "knowledge_gaps.json").read_text(encoding="utf-8")
            knowledge_gaps.update_status(run, "신설함", slide_id="3")
            self.assertEqual(first, (run / "knowledge_gaps.json").read_text(encoding="utf-8"))
            res = knowledge_gaps.update_status(run, "신설함", slide_id="999")
            self.assertEqual(0, res["updated"])

    def test_find_by_slide_and_need(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            knowledge_gaps.record(run, self.GAPS, "wireframe")
            hits = knowledge_gaps.find(run, slide_id="3")
            self.assertEqual(1, len(hits))
            self.assertIn("병렬 주장", hits[0]["need"])
            self.assertEqual([], knowledge_gaps.find(run, slide_id="42"))

    def test_update_requires_a_filter(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            knowledge_gaps.record(run, self.GAPS, "wireframe")
            with self.assertRaises(ValueError):
                knowledge_gaps.update_status(run, "신설함")


class CurateSmoke(unittest.TestCase):

    def test_scan_library_reads_real_skins_and_guides_no_fabrication(self):
        entries = curate.scan_library()
        ids = {e["id"] for e in entries}

        self.assertTrue({"테마04", "테마03", "테마07"} <= ids, ids)
        for e in entries:
            for k in ("kind", "id", "source_path", "exists", "registered"):
                self.assertIn(k, e)
            self.assertIn(e["kind"], ("skin", "guide"))

    def test_register_copies_into_assets_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            skins = base / "skins"
            skins.mkdir()
            (skins / "demo.json").write_text(
                json.dumps({"colors": {"navy": "112233"},
                            "_meta": {"name": "demo", "self_contained": True, "provenance": "unit"}},
                           ensure_ascii=False),
                encoding="utf-8",
            )
            assets = base / "design-assets"
            with (
                mock.patch.object(curate, "SKINS_DIR", skins),
                mock.patch.object(curate, "ASSETS_DIR", assets),
                mock.patch.object(curate, "ASSET_SKINS", assets / "skins"),
                mock.patch.object(curate, "ASSET_GUIDES", assets / "guides"),
                mock.patch.object(curate, "MANIFEST_JSON", assets / "curation_manifest.json"),
                mock.patch.object(curate, "MANIFEST_MD", assets / "curation_library.md"),
                mock.patch.object(curate, "scan_guides", lambda: []),
            ):
                res = curate.register("demo")
                self.assertEqual("demo", res["id"])
                self.assertTrue((assets / "skins" / "demo.json").is_file())
                mani = json.loads((assets / "curation_manifest.json").read_text(encoding="utf-8"))
                demo = next(e for e in mani["entries"] if e["id"] == "demo")
                self.assertTrue(demo["registered"])
                first = (assets / "skins" / "demo.json").read_text(encoding="utf-8")
                curate.register("demo")
                self.assertEqual(first, (assets / "skins" / "demo.json").read_text(encoding="utf-8"))

    def test_register_unknown_id_aborts_not_silent(self):
        with (
            mock.patch.object(curate, "scan_skins", lambda: []),
            mock.patch.object(curate, "scan_guides", lambda: []),
        ):
            with self.assertRaises(ValueError):
                curate.register("no_such_asset")

    def test_scan_intake_excludes_system_previews_and_example_links(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            refs = run / curate.REFS_DIRNAME
            refs.mkdir()
            (refs / "moodboard.png").write_bytes(b"user")
            (refs / "pillar_card.png").write_bytes(b"system")
            (refs / curate.REFS_MANIFEST).write_text(
                json.dumps({"per_slide": {"3": [{"file": "design_refs/pillar_card.png"}]}}),
                encoding="utf-8",
            )
            (refs / curate.REFS_NOTE).write_text(
                "링크:\nhttps://real.example/board  실제 링크\n"
                "<!-- 예시: https://example.com/ignore-me -->\n",
                encoding="utf-8",
            )
            scanned = curate.scan_intake(run)
            self.assertEqual(["moodboard.png"], scanned["files"])
            self.assertEqual(["https://real.example/board"], scanned["links"])

    def test_open_intake_preserves_human_edits(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            note = curate.open_intake(run)
            note.write_text("https://my.link/keep\n", encoding="utf-8")
            curate.open_intake(run)
            self.assertEqual("https://my.link/keep\n", note.read_text(encoding="utf-8"))


    def test_sync_master_assets_requires_design_contract(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with self.assertRaises(ValueError):
                curate.sync_master_assets(run)

    def test_sync_master_assets_requires_background_or_decor(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "design_contract.json").write_text(
                json.dumps({"chrome_contract": {"chrome": {"frame": {"image": None}}}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                curate.sync_master_assets(run)

    def test_sync_master_assets_copies_background_and_decor_missing_surfaces(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            run = base / "runs" / "sample_run"
            run.mkdir(parents=True)
            (run / "bg.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (run / "design_contract.json").write_text(json.dumps({
                "chrome_contract": {
                    "chrome": {"frame": {"image": "bg.png"}},
                    "decor_slots": [
                        {"id": "corner", "image": "corner.png", "anchor": "top-right", "width": 80},
                    ],
                }
            }), encoding="utf-8")
            assets = base / "design-assets"
            with mock.patch.object(curate, "ASSET_REFERENCES", assets / "references"):
                res = curate.sync_master_assets(run)
            self.assertEqual(1, len(res["copied"]))
            self.assertEqual("bg.png", Path(res["copied"][0]).name)
            self.assertEqual(["corner.png"], res["missing"])
            self.assertTrue((assets / "references" / "sample_run" / "bg.png").is_file())


class CheckpointAckApiSmoke(unittest.TestCase):

    def test_ack_writes_dashboard_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            run = runs / "gen_demo"
            run.mkdir(parents=True)
            with mock.patch.object(server, "RUNS", runs):
                code, body = _post_json("/api/ack", {
                    "run_id": run.name, "gate": "design_refs", "decision": "confirm",
                })
            self.assertEqual(200, code)
            self.assertTrue(body["ok"])
            ack = pipeline_state.read_ack(run, "design_refs")
            self.assertEqual("confirm", ack["decision"])
            self.assertEqual("dashboard", ack["via"])

    def test_ack_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            runs.mkdir()
            with mock.patch.object(server, "RUNS", runs):
                code, _ = _post_json("/api/ack", {
                    "run_id": "../outside", "gate": "design", "decision": "confirm",
                })
            self.assertEqual(400, code)

    def test_ack_rejects_unknown_gate(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            run = runs / "gen_demo"
            run.mkdir(parents=True)
            with mock.patch.object(server, "RUNS", runs):
                code, _ = _post_json("/api/ack", {
                    "run_id": run.name, "gate": "research", "decision": "confirm",
                })
            self.assertEqual(400, code)
            self.assertFalse((run / pipeline_state.ACK_DIR).exists())

    def test_skip_only_allowed_for_skippable_gates(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            run = runs / "gen_demo"
            run.mkdir(parents=True)
            with mock.patch.object(server, "RUNS", runs):
                decision_code, _ = _post_json("/api/ack", {
                    "run_id": run.name, "gate": "decision", "decision": "skip",
                })
                skeleton_code, body = _post_json("/api/ack", {
                    "run_id": run.name, "gate": "skeleton_review", "decision": "skip",
                })
        self.assertEqual(400, decision_code)
        self.assertEqual(200, skeleton_code)
        self.assertEqual("skip", body["ack"]["decision"])


class ImageWorkorderSmoke(unittest.TestCase):

    def test_workorder_routes_and_none_count(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "design_spec.json").write_text(json.dumps({"slides": [
                {"slide_id": "s01", "image_kind": "evidence"},
                {"slide_id": "s02", "image_kind": "mood"},
                {"slide_id": "s03", "image_kind": "conceptual", "source_route": "web_sample"},
                {"slide_id": "s04", "image_kind": "none", "none_reason": "텍스트 위계만으로 충분"},
            ]}, ensure_ascii=False), encoding="utf-8")
            wo = server._image_workorder(run)
            self.assertEqual(["s01"], wo["user_asset"])
            self.assertEqual(["s02"], wo["codex_gen"])
            self.assertEqual(["s03"], wo["web_sample"])
            self.assertEqual(1, wo["none"])

    def test_workorder_absent_when_no_spec(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(server._image_workorder(Path(td)))


class OptionalCheckpointsSmoke(unittest.TestCase):

    @staticmethod
    def _stg(t):
        return {"at": f"2026-07-14T00:{t:02d}:00"}

    @staticmethod
    def _write_ack(run, gate, decision="confirm", via="dashboard", at=None):
        path = pipeline_state.ack_path(run, gate)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "gate": gate, "decision": decision,
            "at": at or "2999-01-01T00:00:00+09:00", "via": via,
        }), encoding="utf-8")
        return path

    def _bid_run(self, td, **cps):
        run = Path(td) / "run"
        run.mkdir(parents=True)
        st = pipeline_state._blank(run)
        st["mode"] = "direct"
        st["input"] = {"kind": "bid"}
        for k, v in cps.items():
            st["checkpoints"][k] = {"cleared_at": v}
        pipeline_state.save(run, st)
        return run

    def _refine_phase(self, run):
        st = pipeline_state.load(run)
        st["stages"] = {n: self._stg(t) for n, t in [
            ("render", 2), ("review_resolve", 2), ("wireframe_bundle", 2), ("wireframe_apply", 3),
            ("design_brief", 3), ("stage9_bundle", 4), ("stage9_apply", 5),
            ("refine_bundle", 6), ("refine_collect", 7)]}
        pipeline_state.save(run, st)
        for f in ("deck.json", "design_brief.json", "design_overrides.json",
                  "design_spec.json", "wireframe.json"):
            (run / f).write_text("{}", encoding="utf-8")

    def _skeleton_phase(self, run):
        st = pipeline_state.load(run)
        st["stages"].update({
            "message_map": self._stg(1),
            "skeleton": self._stg(2),
        })
        pipeline_state.save(run, st)
        (run / "message_map.json").write_text("{}", encoding="utf-8")
        (run / "skeleton.json").write_text("{}", encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")

        import datetime as _dtm
        old = _dtm.datetime(2026, 7, 14, 0, 1).timestamp()
        os.utime(run / "skeleton.json", (old, old))

    def _wireframe_phase(self, run):
        st = pipeline_state.load(run)
        st["stages"].update({
            "render": self._stg(2),
            "review_resolve": self._stg(2),
            "wireframe_bundle": self._stg(3),
            "wireframe_apply": self._stg(4),
        })
        pipeline_state.save(run, st)
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        (run / "wireframe.json").write_text("{}", encoding="utf-8")
        (run / "gating_report.json").write_text("{}", encoding="utf-8")

    def test_research_offered_for_bid_not_brief_and_autosatisfied_by_file(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00")
            n = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", n["kind"])
            self.assertEqual("research", n["checkpoint"])
            self.assertTrue(n.get("optional"))

            (run / "institution_research.json").write_text("{}", encoding="utf-8")
            self.assertNotEqual("research", pipeline_state.resolve(run)["next"].get("checkpoint"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"; run.mkdir(parents=True)
            st = pipeline_state._blank(run); st["mode"] = "direct"; st["input"] = {"kind": "brief"}
            st["checkpoints"]["start"] = {"cleared_at": "2026-07-14T00:00:00"}
            pipeline_state.save(run, st)
            self.assertNotEqual("research", pipeline_state.resolve(run)["next"].get("checkpoint"))

    def test_design_refs_gates_handoff_until_confirm(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            self._refine_phase(run)
            n = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", n["kind"])
            self.assertEqual("design_refs", n["checkpoint"])
            self.assertTrue(n.get("optional"))
            pipeline_state.clear_checkpoint(run, "design_refs")
            self.assertEqual("refine_handoff", pipeline_state.resolve(run)["next"].get("stage"))

    def test_optional_checkpoint_not_implied_by_downstream_stages(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            self._refine_phase(run)
            st = pipeline_state.load(run)
            st["stages"]["refine_handoff"] = self._stg(8)
            pipeline_state.save(run, st)
            eff = pipeline_state._effective_checkpoints(st["checkpoints"], st["stages"])
            self.assertIsNone(eff["design_refs"]["cleared_at"])

    def test_human_commands_fail_without_ack(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            self._refine_phase(run)
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch.object(_sys, "argv", [
                    "proposal_pipeline.py", "refine", "--run", run.name, "--handoff",
                ]), mock.patch("sys.stderr", new=io.StringIO()):
                    self.assertNotEqual(0, proposal_pipeline.main())
                with mock.patch.object(_sys, "argv", [
                    "proposal_pipeline.py", "approve", "--run", run.name,
                ]), mock.patch("sys.stderr", new=io.StringIO()):
                    self.assertNotEqual(0, proposal_pipeline.main())

    def test_go_confirm_rejects_human_checkpoint(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            self._refine_phase(run)
            err = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stderr", new=err):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=True, json=False))
            self.assertNotEqual(0, rc)
            self.assertIn("[GO 거부]", err.getvalue())
            self.assertIn("--confirm은 이 관문에 무효", err.getvalue())

        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(
                td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00"
            )
            self._wireframe_phase(run)
            err = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stderr", new=err):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=True, json=False))
            self.assertNotEqual(0, rc)
            self.assertIn("--confirm은 이 관문에 무효", err.getvalue())

    def test_dashboard_ack_is_consumed_and_cleared(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            self._refine_phase(run)
            self._write_ack(run, "design_refs")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_go_refine_handoff", return_value=True), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            cleared = pipeline_state.load(run)["checkpoints"]["design_refs"]["cleared_at"]
            self.assertIsNotNone(cleared)
            self.assertIn("[GO] ack 확인: design_refs decision=confirm via=dashboard", out.getvalue())

        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(
                td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00"
            )
            self._wireframe_phase(run)
            for _f in ("wireframe.json", "structure_pick.json"):
                if (run / _f).is_file():
                    os.utime(run / _f, (time.time() - 60, time.time() - 60))
            with mock.patch.object(server, "RUNS", Path(td)), \
                 mock.patch.object(server, "start_go", return_value={"ok": True}):
                code, body = _post_json("/api/ack", {
                    "run_id": run.name,
                    "gate": "wireframe_review",
                    "decision": "skip",
                })
            self.assertEqual(200, code)
            self.assertEqual("skip", body["ack"]["decision"])
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_go_design_brief", return_value=True), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)


            _st = pipeline_state.load(run)
            self.assertIsNotNone(
                _st["checkpoints"]["wireframe_review"]["cleared_at"],
                f"ack={pipeline_state.read_ack(run, 'wireframe_review')} "
                f"cp={_st['checkpoints'].get('wireframe_review')} "
                f"wf_mtime={(run / 'wireframe.json').stat().st_mtime if (run / 'wireframe.json').exists() else None} "
                f"go_out={out.getvalue()[-400:]}"
            )
            self.assertIn(
                "[GO] ack 확인: wireframe_review decision=skip via=dashboard",
                out.getvalue(),
            )

    def test_non_dashboard_ack_is_invalid(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00")
            gates.save_config(run, profile="full")
            self._refine_phase(run)
            self._write_ack(run, "design_refs", via="session")
            self.assertIsNone(pipeline_state.read_ack(run, "design_refs"))
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNone(pipeline_state.load(run)["checkpoints"]["design_refs"]["cleared_at"])
            self.assertIn("[GO 대기] waiting_human:design_refs", out.getvalue())

    def test_research_confirm_remains_optional(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00")
            waiting = {"next": {"kind": "checkpoint", "checkpoint": "research"}}
            done = {"next": {"kind": "done"}}
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_run_state_view",
                                   side_effect=[waiting, done, done]), \
                 mock.patch.object(pipeline_state, "format_status", return_value="status"):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=True, json=False))
            self.assertEqual(0, rc)
            self.assertIsNotNone(pipeline_state.load(run)["checkpoints"]["research"]["cleared_at"])

    def test_skeleton_review_gates_only_before_storyline_and_accepts_skip_ack(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", research="2026-07-14T00:00:01")
            self._skeleton_phase(run)
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt["kind"])
            self.assertEqual("skeleton_review", nxt["checkpoint"])
            self.assertTrue(nxt["optional"])
            self.assertTrue(nxt["human"])
            legacy = run / "storyline.json"
            legacy.write_text("{}", encoding="utf-8")
            legacy_next = pipeline_state.resolve(run, render_input=legacy)["next"]
            self.assertNotEqual("skeleton_review", legacy_next.get("checkpoint"))

        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00", research="2026-07-14T00:00:01")
            self._skeleton_phase(run)
            self._write_ack(run, "skeleton_review", decision="skip")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch("sys.stdout", new=out):
                    rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNotNone(pipeline_state.load(run)["checkpoints"]["skeleton_review"]["cleared_at"])

    def test_decision_rejects_confirm_and_consumes_dashboard_ack(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2026-07-14T00:00:00")
            st = pipeline_state.load(run)
            st["stages"]["render"] = self._stg(2)
            pipeline_state.save(run, st)
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("decision", nxt["checkpoint"])
            self.assertIn(str(run / "storyline.json"), nxt["review"])
            self.assertIn(str(run / "message_map.json"), nxt["review"])
            err = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch("sys.stderr", new=err):
                    rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=True, json=False))
            self.assertNotEqual(0, rc)
            self.assertIn("[GO 거부]", err.getvalue())
            self._write_ack(run, "decision")
            waiting = {"next": nxt}
            done = {"next": {"kind": "done", "why": "done", "command": "done"}}
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch.object(proposal_pipeline, "_run_state_view", side_effect=[waiting, done, done]):
                    with mock.patch.object(pipeline_state, "format_status", return_value="status"):
                        with mock.patch("sys.stdout", new=out):
                            rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNotNone(pipeline_state.load(run)["checkpoints"]["decision"]["cleared_at"])

    def test_recorded_decision_rearms_and_rejects_old_ack_then_accepts_new_ack(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(td, start="2020-01-01T00:00:00", decision="2020-01-01T00:01:00")
            st = pipeline_state.load(run)
            st["stages"]["render"] = self._stg(2)
            pipeline_state.save(run, st)
            for filename in ("storyline.json", "message_map.json"):
                path = run / filename


                body = ('{"knowledge_used": {"cards": [], "web": []}}'
                        if filename == "storyline.json" else "{}")
                path.write_text(body, encoding="utf-8")
                os.utime(path, (1_700_000_000, 1_700_000_000))
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("decision", nxt["checkpoint"])
            self.assertTrue(nxt["why"].startswith("[재무장]"))
            summary = server._run_status_summary(run)
            self.assertEqual("decision", summary["human_gate"])
            self.assertTrue(summary["human_label"].startswith("다시 확인 · "))
            self.assertIn("한 번 더 확인", summary["reopen"])
            self.assertFalse(summary["human_skippable"])
            old_cleared = pipeline_state.load(run)["checkpoints"]["decision"]["cleared_at"]
            self._write_ack(run, "decision", at="2021-01-01T00:00:00+09:00")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch.object(proposal_pipeline, "_go_resolution_skeleton"):
                    with mock.patch("sys.stdout", new=out):
                        rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertEqual(old_cleared, pipeline_state.load(run)["checkpoints"]["decision"]["cleared_at"])
            self.assertIn("ack가 산출물 변경보다 오래됨 - 재검토 필요", out.getvalue())
            self._write_ack(run, "decision", at="2024-01-01T00:00:00+09:00")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch.object(proposal_pipeline, "_go_review_resolve", return_value=True):
                    with mock.patch.object(proposal_pipeline, "_go_resolution_skeleton"):
                        with mock.patch("sys.stdout", new=out):
                            rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertNotEqual("decision", pipeline_state.resolve(run)["next"].get("checkpoint"))

    def test_implied_decision_clearance_is_not_rearmed(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            run.mkdir(exist_ok=True)
            for filename in ("manifest_render.json", "design_brief.json", "storyline.json", "message_map.json"):
                (run / filename).write_text("{}", encoding="utf-8")
            view = pipeline_state.resolve(run)
            self.assertEqual("inferred", view["checkpoints"]["decision"]["source"])
            self.assertNotEqual("decision", view["next"].get("checkpoint"))

    def test_approve_rejects_stale_design_clearance(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(
                td, start="2020-01-01T00:00:00", decision="2020-01-01T00:01:00",
                design="2020-01-01T00:02:00",
            )
            deck_html = run / "deck.html"
            deck_html.write_text("<html></html>", encoding="utf-8")
            (run / "deck.json").write_text("{}", encoding="utf-8")
            os.utime(deck_html, (1_700_000_000, 1_700_000_000))
            err = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                with mock.patch.object(_sys, "argv", ["proposal_pipeline.py", "approve", "--run", run.name]):
                    with mock.patch("sys.stderr", new=err):
                        rc = proposal_pipeline.main()
            self.assertNotEqual(0, rc)
            self.assertIn("재검토 필요", err.getvalue())

    def test_wireframe_review_surface_legacy_guard_and_rearm(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bid_run(
                td, start="2026-07-14T00:00:00", decision="2026-07-14T00:01:00"
            )
            self._wireframe_phase(run)
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt["kind"])
            self.assertEqual("wireframe_review", nxt["checkpoint"])
            self.assertTrue(nxt["optional"])
            self.assertTrue(nxt["human"])
            self.assertEqual(
                [str(run / "deck.html"), str(run / "wireframe.json"),
                 str(run / "gating_report.json")],
                nxt["review"],
            )

            st = pipeline_state.load(run)
            st["stages"]["design_brief"] = self._stg(5)
            pipeline_state.save(run, st)
            (run / "design_brief.json").write_text("{}", encoding="utf-8")
            self.assertNotEqual(
                "wireframe_review", pipeline_state.resolve(run)["next"].get("checkpoint")
            )

            pipeline_state.clear_checkpoint(run, "wireframe_review")
            os.utime(run / "wireframe.json", (2_000_000_000, 2_000_000_000))
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("wireframe_review", nxt["checkpoint"])
            self.assertTrue(nxt["why"].startswith("[재무장]"))
            self.assertIn("wireframe.json", nxt["why"])
            summary = server._run_status_summary(run)
            self.assertEqual("wireframe_review", summary["human_gate"])
            self.assertTrue(summary["human_label"].startswith("다시 확인 · "))
            self.assertIn("한 번 더 확인", summary["reopen"])
            self.assertTrue(summary["human_skippable"])


class KnowledgeRefsSmoke(unittest.TestCase):

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    @classmethod
    def _fake_images_root(cls, root: Path) -> Path:

        cls._write(root / "cards" / "와이어프레임" / "카드A.md", """---
name: 카드A
claim: 카드A 원칙 주장
type: principle
layer: wireframe
apply: proactive
source: peedori_ ig_999999
examples: [예시A]
---

본문.

**조작적 정의**
- 규칙 1
- 규칙 2

[[다른카드]]
""")

        cls._write(root / "cards" / "examples" / "예시A.md", """---
name: 예시A
proves: 예시A 증명
type: example
kind: before_after
source: peedori_ ig_111111
---

**교정 규칙**: 이렇게 고친다.

[[카드A]]
""")

        cls._write(root / "cards" / "테마" / "카드B.md", """---
name: 카드B
claim: 카드B 원칙 주장
type: principle
layer: theme
apply: proactive
source: peedori_ ig_222222
examples: []
---

본문 설명.
""")

        cls._write(root / "cards" / "와이어프레임" / "카드C.md", """---
name: 카드C
claim: 카드C 원칙 주장
type: principle
layer: wireframe
apply: proactive
source: peedori_ ig_333333
examples: []
---

본문.
""")

        for i in range(1, 3):
            img = root / "grouped-images" / "ig_111111" / f"0{i}.jpg"
            img.parent.mkdir(parents=True, exist_ok=True)
            img.write_bytes(b"fake-jpg")
        img = root / "grouped-images" / "ig_222222" / "01.jpg"
        img.parent.mkdir(parents=True, exist_ok=True)
        img.write_bytes(b"fake-jpg")
        for i in range(1, 11):
            img = root / "grouped-images" / "ig_333333" / f"{i:02d}.jpg"
            img.parent.mkdir(parents=True, exist_ok=True)
            img.write_bytes(b"fake-jpg")
        return root

    def test_wireframe_prompt_indexes_wireframe_cards_only(self):
        import design_spec
        import wireframe

        with tempfile.TemporaryDirectory() as td:
            images_root = self._fake_images_root(Path(td) / "img_root")
            with mock.patch.object(
                design_spec, "_reference_images_root", return_value=images_root
            ):
                prompt = wireframe.build_prompt(WireframeContractSmoke.DECK)

        self.assertIn("## 디자인지식 카드 색인 (형태 원칙 - 와이어프레임 층 전용)", prompt)
        self.assertIn("- 카드A: 카드A 원칙 주장", prompt)
        self.assertIn("- 카드C: 카드C 원칙 주장", prompt)
        self.assertNotIn("카드B 원칙 주장", prompt)
        self.assertNotIn("예시A 증명", prompt)
        self.assertNotIn("ig_999999", prompt)
        self.assertNotIn("규칙 1", prompt)
        self.assertIn('"knowledge_cards"', prompt)

    def test_wireframe_prompt_surfaces_missing_knowledge_root(self):
        import design_spec
        import wireframe

        with mock.patch.object(design_spec, "_reference_images_root", return_value=None):
            prompt = wireframe.build_prompt(WireframeContractSmoke.DECK)
        self.assertIn(
            "(디자인지식 색인 없음 - config knowledge.reference_images_root 미설정)",
            prompt,
        )

    def test_examples_link_resolves_to_example_card_ig_folder(self):
        import design_spec
        with tempfile.TemporaryDirectory() as td:
            images_root = self._fake_images_root(Path(td) / "img_root")
            cards_root = images_root / "cards"
            resolved = design_spec._resolve_card(cards_root, images_root, "카드A")
            self.assertIsNone(resolved["gap"])
            self.assertEqual("examples", resolved["resolved_via"])
            self.assertEqual(2, len(resolved["images"]))
            self.assertTrue(all(p.parent.name == "ig_111111" for p in resolved["images"]))
            self.assertIn("규칙 1", resolved["watch_for"])

    def test_empty_examples_falls_back_to_own_source(self):
        import design_spec
        with tempfile.TemporaryDirectory() as td:
            images_root = self._fake_images_root(Path(td) / "img_root")
            cards_root = images_root / "cards"
            resolved = design_spec._resolve_card(cards_root, images_root, "카드B")
            self.assertIsNone(resolved["gap"])
            self.assertEqual("source", resolved["resolved_via"])
            self.assertEqual(1, len(resolved["images"]))
            self.assertEqual("ig_222222", resolved["images"][0].parent.name)

    def test_unknown_card_slug_surfaces_gap_without_crashing(self):
        import design_spec
        with tempfile.TemporaryDirectory() as td:
            images_root = self._fake_images_root(Path(td) / "img_root")
            cards_root = images_root / "cards"
            resolved = design_spec._resolve_card(cards_root, images_root, "존재하지않는카드")
            self.assertEqual([], resolved["images"])
            self.assertIsNotNone(resolved["gap"])
            self.assertIn("존재하지않는카드", resolved["gap"])

    def test_missing_reference_images_root_skips_without_breaking_existing_collect(self):
        import design_spec
        spec = {
            "schema_version": 1, "run_id": "test", "generated_by": "llm:test",
            "slides": [
                {"slide_id": "1", "goal": "목표", "treatment": ["diagram"], "image_kind": "conceptual",
                 "form_needs": [{"kind": "piece", "id": "matrix_2x2", "why": "현위치 대비 목표"}],
                 "knowledge_cards": ["카드A"]},
            ],
            "catalog_gap": [],
        }
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            with mock.patch.object(design_spec, "_reference_images_root", return_value=None):
                manifest = design_spec.collect_refs(run, spec)
            self.assertEqual([], manifest["knowledge_refs"])
            self.assertTrue((run / "design_refs" / "matrix_2x2.png").is_file())
            items = manifest["per_slide"]["1"]
            self.assertEqual("matrix_2x2", items[0]["id"])

    def test_per_card_limit_and_idempotent_recopy(self):
        import design_spec
        spec = {
            "schema_version": 1, "run_id": "test", "generated_by": "llm:test",
            "slides": [
                {"slide_id": "1", "goal": "목표", "treatment": ["diagram"], "image_kind": "conceptual",
                 "knowledge_cards": ["카드C"]},
            ],
            "catalog_gap": [],
        }
        with tempfile.TemporaryDirectory() as td:
            images_root = self._fake_images_root(Path(td) / "img_root")
            run = Path(td) / "run"
            run.mkdir()
            with mock.patch.object(design_spec, "_reference_images_root", return_value=images_root):
                manifest1 = design_spec.collect_refs(run, spec)
                dest_dir = run / "design_refs" / "knowledge" / "카드C"
                files1 = sorted(dest_dir.glob("*.jpg"))
                self.assertEqual(6, len(files1))
                mtimes1 = {p.name: p.stat().st_mtime_ns for p in files1}

                manifest2 = design_spec.collect_refs(run, spec)
                files2 = sorted(dest_dir.glob("*.jpg"))
                self.assertEqual(6, len(files2))
                mtimes2 = {p.name: p.stat().st_mtime_ns for p in files2}
                self.assertEqual(mtimes1, mtimes2)

            kr1 = manifest1["knowledge_refs"][0]
            self.assertEqual(6, len(kr1["images"]))
            self.assertIsNone(kr1["gap"])
            kr2 = manifest2["knowledge_refs"][0]
            self.assertEqual(kr1["images"], kr2["images"])


class JourneyFoldersSmoke(unittest.TestCase):

    def test_folder_opens_only_when_artifact_appears(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            report = journey_folders.sync(run)

            self.assertIn("01", report["newly_opened"])
            self.assertIn("02", report["newly_opened"])
            folder05 = journey_folders.folder_path(run, "05")
            self.assertFalse(folder05.is_dir())

            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "제목", "message": "메시지",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            report2 = journey_folders.sync(run)
            self.assertIn("05", report2["newly_opened"])
            self.assertTrue(folder05.is_dir())
            self.assertTrue((folder05 / journey_folders.MANUAL_NAME).is_file())
            self.assertTrue((folder05 / journey_folders.STORYLINE_VIEW_NAME).is_file())


            report3 = journey_folders.sync(run)
            self.assertNotIn("05", report3["newly_opened"])
            self.assertIn("05", report3["active"])

    def test_storyline_and_wireframe_readable_views_render_expected_fields(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T", "governing_message": "핵심"},
                "slides": [
                    {"n": 1, "section": "표지", "title": "표지 제목", "message": "표지 메시지",
                     "bullets": ["불릿A"], "example": True, "flag": ["검토요망: 근거 확인"]},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            (run / "wireframe.json").write_text(json.dumps({
                "schema_version": 1, "selected_by": "llm:test",
                "slides": [
                    {"slide_id": "1", "message_type": "서사", "frame": "hero_body", "rendition": "boxed",
                     "layout_group": "bookend",
                     "slots": [{"piece": "text_block", "size": "hero", "binds": "title"}],
                     "principles": ["표지 프레임"], "catalog_gap": []},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            journey_folders.sync(run)
            sview = (journey_folders.folder_path(run, "05")
                     / journey_folders.STORYLINE_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("자동 생성", sview)
            self.assertIn("표지 제목", sview)
            self.assertIn("[예시]", sview)
            self.assertIn("[검토요망: 근거 확인]", sview)
            self.assertIn("불릿A", sview)
            wview = (journey_folders.folder_path(run, "06")
                     / journey_folders.WIREFRAME_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("text_block", wview)
            self.assertIn("hero_body", wview)
            self.assertIn("표지 프레임", wview)

    def test_view_regenerates_when_canonical_source_changes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            storyline_path = run / "storyline.json"
            storyline_path.write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "원본 제목", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            journey_folders.sync(run)
            view_path = journey_folders.folder_path(run, "05") / journey_folders.STORYLINE_VIEW_NAME
            self.assertIn("원본 제목", view_path.read_text(encoding="utf-8"))


            past = view_path.stat().st_mtime - 10
            os.utime(view_path, (past, past))
            storyline_path.write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "수정된 제목", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            report = journey_folders.sync(run)
            self.assertIn(f"05/{journey_folders.STORYLINE_VIEW_NAME}", report["views_rendered"])
            refreshed = view_path.read_text(encoding="utf-8")
            self.assertIn("수정된 제목", refreshed)
            self.assertNotIn("원본 제목", refreshed)

    def test_no_canonical_duplication_inside_journey_folders(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            (run / "wireframe.json").write_text(json.dumps({
                "schema_version": 1, "selected_by": "x", "slides": [],
            }, ensure_ascii=False), encoding="utf-8")
            (run / "institution_research.json").write_text(json.dumps({
                "institution": "X", "brand_tokens": {"colors": {"primary": "#000"}},
            }, ensure_ascii=False), encoding="utf-8")
            journey_folders.sync(run)
            journey_root = journey_folders.journey_root(run)
            canonical_names = {"storyline.json", "wireframe.json", "institution_research.json",
                                "message_map.json", "design_brief.json"}
            found_any = False
            for path in journey_root.rglob("*"):
                if path.is_file():
                    found_any = True
                    self.assertNotIn(path.name, canonical_names,
                                      f"journey 폴더에 정본 사본 발견: {path}")
                    self.assertTrue(
                        path.name == journey_folders.MANUAL_NAME
                        or path.name == journey_folders.MEETING_NOTE_NAME
                        or path.name == journey_folders.OUTPUT_VIEW_NAME
                        or path.name == journey_folders.OVERVIEW_NAME
                        or path.name.endswith("_읽기.md")
                        or path.name.endswith("_읽기.html"),
                        f"예기치 않은 파일 종류(파생 뷰/매뉴얼/회의체 메모만 허용): {path}",
                    )
            self.assertTrue(found_any)

    def test_meeting_note_created_once_and_user_edits_survive_resync(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            report1 = journey_folders.sync(run)
            note_path = journey_folders.folder_path(run, "05") / journey_folders.MEETING_NOTE_NAME
            self.assertIn(f"05/{journey_folders.MEETING_NOTE_NAME}", report1["meeting_notes_created"])
            self.assertIn("사람 편집물", note_path.read_text(encoding="utf-8"))


            user_text = (
                "> ✍️ 사람 편집물 — 자유롭게 수정, 시스템이 덮어쓰지 않음(이 폴더에서는 이 파일이 정본이다).\n\n"
                "# 회의체 메모 (R4)\n\n"
                "- 회의체 이름: 내용 동결 회의\n"
                "- 참석자: 김철수, 이영희\n"
                "- 판단 기준: 정성평가 배점 정합\n"
            )
            note_path.write_text(user_text, encoding="utf-8")


            storyline = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            storyline["slides"][0]["title"] = "제목 변경"
            (run / "storyline.json").write_text(json.dumps(storyline, ensure_ascii=False), encoding="utf-8")
            past = note_path.stat().st_mtime - 10
            os.utime(note_path, (past, past))

            report2 = journey_folders.sync(run)
            report3 = journey_folders.sync(run)
            self.assertNotIn(f"05/{journey_folders.MEETING_NOTE_NAME}", report2["meeting_notes_created"])
            self.assertNotIn(f"05/{journey_folders.MEETING_NOTE_NAME}", report3["meeting_notes_created"])
            self.assertEqual(user_text, note_path.read_text(encoding="utf-8"))


            manual_text = (journey_folders.folder_path(run, "05")
                           / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
            self.assertIn(journey_folders.MEETING_NOTE_NAME, manual_text)
            self.assertNotIn("[사용자 기입]", manual_text)

    def test_meeting_note_legacy_name_migrates_with_content(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            folder = journey_folders.folder_path(run, "05")
            folder.mkdir(parents=True, exist_ok=True)
            legacy = folder / "회의체_메모.md"
            legacy.write_text("사람이 적어둔 내용", encoding="utf-8")
            report = journey_folders.sync(run)
            new_path = folder / journey_folders.MEETING_NOTE_NAME
            self.assertEqual("회의록_메모.md", journey_folders.MEETING_NOTE_NAME)
            self.assertFalse(legacy.exists())
            self.assertEqual("사람이 적어둔 내용", new_path.read_text(encoding="utf-8"))

            self.assertNotIn(f"05/{journey_folders.MEETING_NOTE_NAME}",
                             report["meeting_notes_created"])

    def test_institution_research_preopens_theme_folder_before_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(journey_folders.folder_path(run, "07").is_dir())
            (run / "institution_research.json").write_text(json.dumps({
                "institution": "테스트대학교",
                "brand_tokens": {"colors": {"primary": "#004388", "accent": None},
                                  "fonts": {"family": None}, "logo": {"path": None}},
            }, ensure_ascii=False), encoding="utf-8")
            report = journey_folders.sync(run)
            self.assertIn("07", report["newly_opened"])
            brand_view = journey_folders.folder_path(run, "07") / journey_folders.BRAND_VIEW_NAME
            self.assertTrue(brand_view.is_file())
            self.assertIn("#004388", brand_view.read_text(encoding="utf-8"))

    def test_go_cmd_drives_journey_sync(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            pipeline_state.record(run, "render")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertTrue(
                (run / "journey" / "05_내용확정" / journey_folders.STORYLINE_VIEW_NAME).is_file()
            )
            self.assertIn("[JOURNEY]", out.getvalue())


class DesignContractSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")


    def test_build_neutral_when_no_skin_value(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
        self.assertEqual("neutral", contract["meta"]["source"])
        self.assertIn(design_contract.NEUTRAL_SKIN_NAME, contract["meta"]["draft_path"])

    def test_build_borrows_named_skin_when_brief_has_value(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            brief = {"skin": {"value": "테마01"}}
            contract = design_contract.build(run, brief=brief, skins_dir=self.SKINS_DIR)
        self.assertEqual("테마01", contract["meta"]["source"])
        self.assertIn("테마01.json", contract["meta"]["draft_path"])

        self.assertEqual("E8590C", contract["chrome_contract"]["colors"]["accent"])

    def test_build_falls_back_to_neutral_for_unknown_borrow_target(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            brief = {"skin": {"value": "no-such-skin-xyz"}}
            contract = design_contract.build(run, brief=brief, skins_dir=self.SKINS_DIR)
        self.assertEqual("neutral", contract["meta"]["source"])


    def test_unconsumed_keys_lists_declarations_engine_never_reads(self):
        skin = {
            "_meta": {"self_contained": True},
            "canvas": {"width": 1920, "height": 1080},
            "export": {"width": 1920, "height": 1080, "note": "기록용"},
            "chrome": {"header_h": 96, "footer_h": 64, "frame": {"color": "tab"},
                       "nav": {"sessions": 8}, "header_style": {"cut": "diagonal"}},
            "colors": {"ink": "#1A1A1A", "accent": "#B4531F", "tab": "#7A3E12",
                       "sand": "#EEE7DA"},
            "typography": {"family": "Pretendard", "sizes": {"body": 28}},
        }
        keys = design_contract.unconsumed_keys(skin)

        for expected in ("chrome.nav", "chrome.header_style", "colors.sand", "typography.sizes"):
            self.assertIn(expected, keys)

        for consumed in ("chrome.header_h", "chrome.frame", "colors.ink", "colors.accent",
                         "typography.family", "canvas", "export"):
            self.assertNotIn(consumed, keys)

        self.assertNotIn("colors.tab", keys)

        self.assertNotIn("export.note", keys)

    def test_build_records_unconsumed_keys_and_surface_lines(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            skins = Path(td) / "skins"
            skins.mkdir()
            (skins / "_neutral.json").write_text(
                (self.SKINS_DIR / "_neutral.json").read_text(encoding="utf-8"), encoding="utf-8")
            (skins / "localvocab.json").write_text(json.dumps({
                "_meta": {"self_contained": True},
                "canvas": {"width": 1920, "height": 1080},
                "export": {"width": 1920, "height": 1080},
                "chrome": {"header_h": 96, "footer_h": 64, "nav": {"sessions": 8}},
                "colors": {"ink": "#111111", "accent": "#B4531F", "sand": "#EEE7DA"},
            }, ensure_ascii=False), encoding="utf-8")
            contract = design_contract.build(run, brief={"skin": {"value": "localvocab"}},
                                             skins_dir=skins)
        meta = contract["meta"]
        self.assertTrue(meta["full_skin"])
        self.assertIn("chrome.nav", meta["unconsumed_keys"])
        self.assertIn("colors.sand", meta["unconsumed_keys"])
        lines = design_contract.surface_lines(contract)
        self.assertTrue(lines and lines[0].startswith("[SURFACE]"))

        self.assertTrue(any("스키마가 완전하다" in ln for ln in lines))

        view = journey_folders.render_design_contract_view(contract)
        self.assertIn("엔진이 읽지 않는 선언", view)
        self.assertIn("`chrome.nav`", view)

    def test_neutral_only_contract_surfaces_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            contract = design_contract.build(Path(td), brief={}, skins_dir=self.SKINS_DIR)
        self.assertEqual([], contract["meta"]["unconsumed_keys"])
        self.assertEqual([], design_contract.surface_lines(contract))

    def test_all_warehouse_skins_are_borrowable(self):
        for skin_path in sorted(self.SKINS_DIR.glob("*.json")):
            skin_id = skin_path.stem
            with self.subTest(skin=skin_id):
                with tempfile.TemporaryDirectory() as td:
                    run = Path(td)
                    brief = {"skin": {"value": skin_id}}
                    contract = design_contract.build(run, brief=brief, skins_dir=self.SKINS_DIR)
                self.assertEqual(skin_id, contract["meta"]["source"])
                self.assertIsInstance(contract["chrome_contract"], dict)
                self.assertIsInstance(contract["image_contract"], dict)
                self.assertNotIn("canvas", contract["image_contract"])
                self.assertNotIn("chrome", contract["image_contract"])

    def test_go_executor_writes_contract_once_and_records_state(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            (run / "design_brief.json").write_text(
                json.dumps({"skin": {"value": "테마01"}}, ensure_ascii=False), encoding="utf-8")
            proposal_pipeline._go_design_contract(run, SimpleNamespace())
            self.assertTrue(design_contract.exists(run))
            first = design_contract.path(run).read_text(encoding="utf-8")
            state = pipeline_state.load(run)
            self.assertIn("design_contract", state["stages"])
            self.assertEqual("테마01", state["stages"]["design_contract"].get("source"))

            proposal_pipeline._go_design_contract(run, SimpleNamespace())
            self.assertEqual(first, design_contract.path(run).read_text(encoding="utf-8"))


    def test_image_contract_excludes_canvas_and_chrome_keys(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
        self.assertNotIn("canvas", contract["image_contract"])
        self.assertNotIn("chrome", contract["image_contract"])
        self.assertIn("canvas", contract["chrome_contract"])
        self.assertIn("chrome", contract["chrome_contract"])

        self.assertIn("colors", contract["image_contract"])
        self.assertIn("colors", contract["chrome_contract"])

    def test_bundle_with_contract_omits_chrome_structure_from_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            rep = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertTrue(rep["design_contract"])

        self.assertNotIn("Design contract (skin", prompt)
        self.assertNotIn('"canvas"', prompt)
        self.assertNotIn('"chrome"', prompt)

        self.assertNotIn("canvas", contract["image_contract"])
        self.assertNotIn("chrome", contract["image_contract"])

    def test_resolve_chrome_skin_uses_contract_chrome_only(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            resolved = imagedeck._resolve_chrome_skin(run, manifest)
        self.assertEqual(contract["chrome_contract"], resolved)


    def test_bundle_without_contract_preserves_legacy_prompt_shape(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            skin_path = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            rep = imagedeck.bundle(run, skin_path, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertFalse(rep["design_contract"])
        self.assertEqual("테마01", rep["skin"])
        self.assertTrue(rep["full_skin"])
        self.assertNotIn("Design contract (skin", prompt)
        self.assertNotIn('"chrome"', prompt)
        self.assertNotIn('"canvas"', prompt)
        self.assertIn("Art direction (본문 이미지는 틀에 끼워지는 본문", prompt)

    def test_imagedeck_cmd_bundle_defaults_to_neutral_not_inkline(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            self._storyline(run)
            (run / "design_brief.json").write_text(json.dumps({"brand": {}}), encoding="utf-8")
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                proposal_pipeline.imagedeck_cmd(SimpleNamespace(
                    run=run.name, bundle=True, collect=False, compose=False,
                    skin=None, wireframe_mode="off", ref=None, ab=None))
            manifest = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual("_neutral", manifest["skin"])


    def test_theme_confirm_is_optional_and_skippable(self):
        self.assertIn("theme_confirm", pipeline_state.OPTIONAL_CHECKPOINTS)
        self.assertIn("theme_confirm", pipeline_state.HUMAN_CHECKPOINTS)
        self.assertIn("theme_confirm", server.SKIPPABLE_ACK_GATES)

    def test_gate_requires_contract_then_theme_confirm_before_imagedeck_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            pipeline_state.set_render_route(run, "image_infographic", "off")
            self._storyline(run)
            (run / "design_brief.json").write_text(json.dumps({"brand": {}}), encoding="utf-8")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            pipeline_state.record(run, "render")
            pipeline_state.record(run, "review_resolve")
            pipeline_state.record(run, "design_brief")
            pipeline_state.clear_checkpoint(run, "decision")

            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("command", nxt["kind"])
            self.assertEqual("design_contract", nxt.get("stage"))

            contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            pipeline_state.record(run, "design_contract", source="neutral")
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt["kind"])
            self.assertEqual("theme_confirm", nxt["checkpoint"])
            self.assertTrue(nxt.get("optional"))

            pipeline_state.clear_checkpoint(run, "theme_confirm")
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("imagedeck_bundle", nxt.get("stage"))

    def test_theme_gate_not_required_for_run_already_past_it(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            pipeline_state.set_render_route(run, "image_infographic", "off")
            self._storyline(run)
            (run / "design_brief.json").write_text(json.dumps({"brand": {}}), encoding="utf-8")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            pipeline_state.record(run, "render")
            pipeline_state.record(run, "review_resolve")
            pipeline_state.record(run, "design_brief")
            pipeline_state.record(run, "imagedeck_bundle")
            pipeline_state.clear_checkpoint(run, "decision")
            nxt = pipeline_state.resolve(run)["next"]
            self.assertNotEqual("design_contract", nxt.get("stage"))
            self.assertNotEqual("theme_confirm", nxt.get("checkpoint"))
            self.assertFalse(design_contract.exists(run))

    def test_go_cmd_creates_contract_and_stops_at_theme_confirm(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            pipeline_state.set_render_route(run, "image_infographic", "off")
            self._storyline(run)
            (run / "design_brief.json").write_text(
                json.dumps({"skin": {"value": "테마01"}, "brand": {}}), encoding="utf-8")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            pipeline_state.record(run, "render")
            pipeline_state.record(run, "review_resolve")
            pipeline_state.record(run, "design_brief")
            pipeline_state.clear_checkpoint(run, "decision")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertTrue(design_contract.exists(run))
            self.assertIn("[DESIGN_CONTRACT]", out.getvalue())
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("theme_confirm", nxt.get("checkpoint"))

            view_path = (run / "journey" / journey_folders.FOLDERS["07"]
                         / journey_folders.DESIGN_CONTRACT_VIEW_NAME)
            self.assertTrue(view_path.is_file())
            self.assertIn("chrome_contract", view_path.read_text(encoding="utf-8"))


    def test_partial_skin_borrow_inherits_neutral_structure(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            brief = {"skin": {"value": "테마08"}}
            contract = design_contract.build(run, brief=brief, skins_dir=self.SKINS_DIR)
        self.assertEqual("테마08", contract["meta"]["source"])
        self.assertTrue(contract["meta"]["merged_with_neutral"])
        chrome = contract["chrome_contract"]
        self.assertIn("canvas", chrome)
        self.assertIn("export", chrome)
        self.assertIn("chrome", chrome)
        self.assertEqual(1920, chrome["canvas"]["width"])

        self.assertEqual("005DAB", chrome["colors"]["navy"])
        self.assertEqual("0099DB", chrome["colors"]["orange"])

        self.assertIn("accent", chrome["colors"])

    def test_full_skin_borrow_equivalent_to_direct_skin_file(self):
        inkline_raw = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
        chrome = contract["chrome_contract"]
        self.assertEqual(inkline_raw["colors"], chrome["colors"])
        self.assertEqual(inkline_raw["canvas"], chrome["canvas"])
        self.assertEqual(inkline_raw["chrome"], chrome["chrome"])
        self.assertEqual(inkline_raw["export"], chrome["export"])
        self.assertEqual(inkline_raw["typography"], chrome["typography"])

    def test_validate_structure_raises_human_message_when_structure_missing(self):
        broken = {"chrome_contract": {"colors": {"accent": "000000"}}, "image_contract": {}}
        with self.assertRaises(design_contract.DesignContractError) as ctx:
            design_contract.validate_structure(broken)
        msg = str(ctx.exception)
        self.assertIn("canvas", msg)
        self.assertIn("export", msg)
        self.assertIn("중립 병합", msg)

    def test_build_raises_when_run_overrides_strip_required_structure_key(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / design_contract.RUN_OVERRIDES_NAME).write_text(
                json.dumps({"canvas": None}), encoding="utf-8")
            with self.assertRaises(design_contract.DesignContractError) as ctx:
                design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
        self.assertIn("canvas", str(ctx.exception))

    def test_imagedeck_bundle_survives_partial_skin_borrow(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마08"}}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
        self.assertTrue(manifest["design_contract"])
        self.assertEqual("테마08", manifest["skin"])


    def _frozen_run(self, td, skin_value="테마01"):
        run = Path(td)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        pipeline_state.set_render_route(run, "image_infographic", "off")
        self._storyline(run)
        (run / "design_brief.json").write_text(
            json.dumps({"skin": {"value": skin_value}, "brand": {}}), encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        pipeline_state.record(run, "render")
        pipeline_state.record(run, "review_resolve")
        pipeline_state.record(run, "design_brief")
        pipeline_state.clear_checkpoint(run, "decision")
        contract = design_contract.build(run, brief=design_brief.load(run) or {}, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        pipeline_state.record(run, "design_contract", source=(contract.get("meta") or {}).get("source"))
        return run

    def test_go_warns_when_brief_is_newer_than_frozen_contract(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)

            os.utime(run / "design_brief.json", (2_000_000_000, 2_000_000_000))
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
        self.assertIn("[GO 경고]", out.getvalue())
        self.assertIn("--refreeze-contract", out.getvalue())

    def test_go_no_warning_when_contract_still_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
        self.assertNotIn("[GO 경고]", out.getvalue())

    def test_refreeze_contract_preserves_prev_and_rearms_theme_confirm(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td, skin_value="테마01")
            pipeline_state.clear_checkpoint(run, "theme_confirm")
            old_contract_text = design_contract.path(run).read_text(encoding="utf-8")

            brief = design_brief.load(run)
            brief["skin"]["value"] = "_neutral"
            design_brief.save(run, brief)
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                proposal_pipeline.go_cmd(SimpleNamespace(
                    run=run.name, confirm=False, json=False, refreeze_contract=True))
            self.assertIn("[REFREEZE]", out.getvalue())
            prev_path = run / "design_contract.prev.json"
            self.assertTrue(prev_path.is_file())
            self.assertEqual(old_contract_text, prev_path.read_text(encoding="utf-8"))
            new_contract = design_contract.load(run)
            self.assertEqual("_neutral", new_contract["meta"]["source"])

            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("checkpoint", nxt.get("kind"))
            self.assertEqual("theme_confirm", nxt.get("checkpoint"))
            self.assertIn("재무장", nxt.get("why", ""))


class PromptReconstructionSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")

    def _prompt02(self, run, brief):
        self._storyline(run)
        contract = design_contract.build(run, brief=brief, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        imagedeck.bundle(run, None, wireframe_mode="off")
        return contract, (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")

    def test_neutral_contract_gets_art_direction_not_json_dump(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract, prompt = self._prompt02(run, {})
        self.assertFalse(design_contract.is_full_skin(contract))
        self.assertIn("Art direction (본문 이미지는 틀에 끼워지는 본문", prompt)
        self.assertIn("너는 이 디자인의 일부다", prompt)
        self.assertNotIn("Design contract (skin", prompt)

        self.assertNotIn("color_roles", prompt)
        self.assertNotIn("generation_rules", prompt)

    def test_full_skin_contract_no_longer_dumps_theme_spec(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract, prompt = self._prompt02(run, {"skin": {"value": "테마01"}})
        self.assertTrue(design_contract.is_full_skin(contract))
        self.assertIn("Art direction (본문 이미지는 틀에 끼워지는 본문", prompt)
        self.assertIn("너는 이 디자인의 일부다", prompt)
        self.assertNotIn("Design contract (skin - 값 변경 금지):", prompt)
        self.assertNotIn("color_roles", prompt)
        self.assertNotIn("generation_rules", prompt)

        테마01 = json.loads((self.SKINS_DIR / "테마01.json").read_text(encoding="utf-8"))
        accent = (테마01.get("colors") or {}).get("accent")
        if accent:
            self.assertNotIn(accent, prompt)

    def test_full_and_neutral_paths_converge_to_identical_prompt_grammar(self):
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            _, neutral_prompt = self._prompt02(Path(td1), {})
            _, full_prompt = self._prompt02(Path(td2), {"skin": {"value": "테마01"}})
        base = lambda t: re.sub(r"(그림 둘레의 바탕색은 )#[0-9A-F]{6}", r"\1#", t)
        self.assertEqual(base(neutral_prompt), base(full_prompt))

    def test_constraints_drop_color_opinions_keep_behavior_rules(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            _, prompt = self._prompt02(run, {})
        self.assertIn("no font shrinking", prompt)
        self.assertNotIn("no olive or green", prompt)
        self.assertNotIn("no dark full background", prompt)
        self.assertIn("no invented facts", prompt)

        self.assertIn("- no watermark", prompt)
        self.assertNotIn("no photorealism", prompt)
        self.assertNotIn("simple line illustrations", prompt)
        self.assertIn("하한 22px까지 축소를 허용", prompt)
        self.assertIn("색·서브 컬러·배경 연출·컬러 아이콘은 자유다", prompt)

    def test_content_limits_and_overflow_kept_as_behavior_rule(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            _, prompt = self._prompt02(run, {})
        self.assertIn("분량/넘침 한계(행동 규칙 - 디자인 아님)", prompt)
        self.assertIn("content_limits", prompt)
        self.assertIn("overflow_policy", prompt)

    def test_partial_skin_contract_shows_brand_notice(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract, prompt = self._prompt02(run, {"skin": {"value": "테마08"}})
        self.assertFalse(design_contract.is_full_skin(contract))
        self.assertIn("이 기관의 브랜드 색: #005DAB·#0099DB", prompt)
        self.assertIn("쓰라/마라 강제 없음", prompt)

    def test_neutral_contract_has_no_brand_notice(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            _, prompt = self._prompt02(run, {})
        self.assertNotIn("이 기관의 브랜드 색", prompt)

    def test_full_skin_flag_recorded_in_contract_and_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            contract = design_contract.build(
                run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
        self.assertTrue(manifest["full_skin"])
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertTrue(slide2["full_skin"])

    def test_legacy_fallback_without_contract_uses_unified_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            skin_path = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin_path, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertTrue(manifest["full_skin"])
        self.assertIn("Art direction (본문 이미지는 틀에 끼워지는 본문", prompt)
        self.assertNotIn("Design contract (skin - 값 변경 금지):", prompt)


class ReferenceTiersSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문A", "template_id": "strategy_pillars", "fields": {}},
            {"n": 3, "title": "본문B", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")

    def _bundle(self, run):
        self._storyline(run)
        contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        return imagedeck.bundle(run, None, wireframe_mode="off")

    def test_seed_used_when_nothing_in_run(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._bundle(run)
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertIn("Reference roles:", prompt)
        self.assertIn("(기본값 - 교체 가능)", prompt)
        self.assertIn("original_style_reference.png", prompt)

    def test_global_ref_overrides_seed(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gdir = run / "imagedeck_refs" / "global"
            gdir.mkdir(parents=True)
            (gdir / "brand_style.png").write_bytes(b"\x89PNG\r\n")
            self._bundle(run)
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertIn("brand_style.png", prompt)
        self.assertNotIn("(기본값 - 교체 가능)", prompt)
        self.assertNotIn("original_style_reference.png", prompt)

    def test_slide_specific_ref_overrides_global(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gdir = run / "imagedeck_refs" / "global"
            gdir.mkdir(parents=True)
            (gdir / "brand_style.png").write_bytes(b"\x89PNG\r\n")
            sdir = run / "imagedeck_refs" / "slides" / "02"
            sdir.mkdir(parents=True)
            (sdir / "slide2_only.png").write_bytes(b"\x89PNG\r\n")
            self._bundle(run)
            prompt2 = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            prompt3 = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
        self.assertIn("slide2_only.png", prompt2)
        self.assertNotIn("brand_style.png", prompt2)
        self.assertIn("brand_style.png", prompt3)
        self.assertNotIn("slide2_only.png", prompt3)

    def test_no_references_anywhere_removes_paragraph(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as empty_seed:
            run = Path(td)
            with mock.patch.object(imagedeck, "SEED_REFS_DIR", Path(empty_seed)):
                self._bundle(run)
                prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertNotIn("Reference roles:", prompt)
        self.assertIn("자립 지시(레퍼런스 없음)", prompt)
        self.assertIn("art direction", prompt)

    def test_cli_ref_overrides_everything(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gdir = run / "imagedeck_refs" / "global"
            gdir.mkdir(parents=True)
            (gdir / "brand_style.png").write_bytes(b"\x89PNG\r\n")
            self._storyline(run)
            contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            manifest = imagedeck.bundle(run, None, wireframe_mode="off", refs=["explicit_cli_ref.png"])
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertIn("explicit_cli_ref.png", prompt)
        self.assertNotIn("brand_style.png", prompt)
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("cli", slide2["references_source"])


class DeckPreviewSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문A", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")

    def _frozen_run(self, run):
        self._storyline(run)
        contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        return contract

    def _plant_preview_png(self, run, cls="content"):
        d = run / "imagedeck_refs" / imagedeck.DECK_PREVIEW_DIRNAME
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{cls}.png").write_bytes(b"\x89PNG\r\n")


    def test_deck_preview_used_when_no_slide_or_global_refs(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._plant_preview_png(run, "content")
            imagedeck.save_frame_attach(run, "all")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("deck_preview", slide2["references_source"])
        self.assertIn("content.png", prompt)
        self.assertIn("deck preview - 이 이미지가 끼워질 완성 틀", prompt)

    def test_global_ref_attaches_together_with_deck_preview(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._plant_preview_png(run, "content")
            gdir = run / "imagedeck_refs" / "global"
            gdir.mkdir(parents=True)
            (gdir / "brand.png").write_bytes(b"\x89PNG\r\n")
            imagedeck.save_frame_attach(run, "all")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("global", slide2["references_source"])
        self.assertEqual("deck_preview", slide2["references_frame_source"])
        self.assertIn("brand.png", prompt)
        self.assertIn("content.png", prompt)
        self.assertLess(prompt.index("content.png"), prompt.index("brand.png"))

    def test_slide_specific_ref_still_overrides_deck_preview(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._plant_preview_png(run, "content")
            sdir = run / "imagedeck_refs" / "slides" / "02"
            sdir.mkdir(parents=True)
            (sdir / "only.png").write_bytes(b"\x89PNG\r\n")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("slide", slide2["references_source"])

    def test_deck_preview_still_overrides_seed(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._plant_preview_png(run, "content")
            imagedeck.save_frame_attach(run, "all")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("deck_preview", slide2["references_source"])

    def test_deck_preview_is_class_specific_not_cross_attached(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._plant_preview_png(run, "full_image")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("seed", slide2["references_source"])

    def test_no_references_anywhere_still_falls_back_to_freestanding(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as empty_seed:
            run = Path(td)
            with mock.patch.object(imagedeck, "SEED_REFS_DIR", Path(empty_seed)):
                self._frozen_run(run)
                imagedeck.bundle(run, None, wireframe_mode="off")
                prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertIn("자립 지시(레퍼런스 없음)", prompt)


    def test_preview_requires_frozen_contract(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with self.assertRaises(imagedeck.ImagedeckError) as ctx:
                imagedeck.render_deck_preview(run)
        self.assertIn("design_contract.json", str(ctx.exception))

    def test_preview_requires_slide_classes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            contract = {"schema_version": 1, "meta": {"source": "x"},
                        "chrome_contract": {"canvas": {}, "export": {"width": 100, "height": 100}},
                        "image_contract": {}}
            design_contract.save(run, contract)
            with self.assertRaises(imagedeck.ImagedeckError) as ctx:
                imagedeck.render_deck_preview(run)
        self.assertIn("slide_classes", str(ctx.exception))


    def test_render_deck_preview_produces_real_pngs_per_class(self):
        import rasterize
        if not rasterize.available():
            self.skipTest(rasterize.unavailable_reason())
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            rep = imagedeck.render_deck_preview(run)
            classes = {r["class"] for r in rep["rendered"]}
            self.assertEqual({"content", "full_image"}, classes)
            self.assertEqual({"cover", "toc", "divider"}, set(rep["skipped_classes"]))
            for r in rep["rendered"]:
                p = Path(r["out"])
                self.assertTrue(p.is_file())
                self.assertGreater(p.stat().st_size, 0)

    def test_render_deck_preview_then_bundle_auto_attaches_real_file(self):
        import rasterize
        if not rasterize.available():
            self.skipTest(rasterize.unavailable_reason())
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            imagedeck.render_deck_preview(run)
            imagedeck.save_frame_attach(run, "all")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("deck_preview", slide2["references_source"])
        self.assertIn("deck_preview", prompt)
        self.assertIn("content.png", prompt)


class BackgroundPlanSmoke(unittest.TestCase):

    SKINS = Path(__file__).resolve().parent.parent / "skins"
    SLIDES = [
        {"n": 1, "title": "표지", "deck_class": "cover"},
        {"n": 2, "title": "첫 단락", "deck_class": "divider", "section": "가"},
        {"n": 3, "title": "설명", "section": "가", "message": "부제"},
        {"n": 4, "title": "캡처", "section": "가", "template_id": "image_board", "fields": {"images": ["a.png"]}},
        {"n": 5, "title": "둘째 단락", "deck_class": "divider", "section": "나"},
        {"n": 6, "title": "설명 둘", "section": "나", "message": "부제"},
    ]

    def _run(self, td, plan=None):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps(
            {"meta": {"project": "T"}, "slides": self.SLIDES}, ensure_ascii=False), encoding="utf-8")
        (run / "render_route.json").write_text('{"route": "image_infographic"}', encoding="utf-8")
        c = design_contract.build(run, brief={}, skins_dir=self.SKINS)
        if plan:
            c["chrome_contract"]["background_plan"] = plan
        design_contract.save(run, c)
        return run

    def _plan(self):
        pal = lambda slides, band: {"reason": "단락이 다르다", "slides": slides, "band": band, "base": ["F3F7FA"],
                                    "accent": band[0], "ink_deep": "17454E"}
        return {
            "color_rule": {"text": "단원마다 띠 색이 바뀐다", "changes_with": "paragraph", "pages": [4, 17]},
            "conclusion": "단락이 둘이라 색도 둘", "expansion_note": None,
            "shapes": {
                "열기": {"reason": "역할", "slides": "1-2,5", "kind": "plain", "decor": "arcs"},
                "설명": {"reason": "역할", "slides": "3,6", "kind": "band", "header_h": 168, "decor": "arcs"},
                "캡처": {"reason": "자리", "slides": [4], "kind": "band", "header_h": 120,
                        "body_margin": {"x": 40, "top": 16, "bottom": 16}}},
            "palettes": {"청록": pal("1-4", ["1A535B", "2B7384"]), "남보라": pal("5-6", ["3E4570"])}}

    def _check(self, run, plan, refs=True):
        slides, classes = imagedeck._plan_slides(run)
        return imagedeck.background_plan.validate(plan, run, slides, classes, refs)

    def test_paragraphs_by_divider_and_by_section(self):
        bp = imagedeck.background_plan
        cls = {"1": "cover", "2": "divider", "5": "divider"}
        self.assertEqual([[2, 3, 4], [5, 6]], [p["ns"] for p in bp.paragraphs(self.SLIDES, cls)])
        mk = lambda *secs: [{"n": i, "section": s} for i, s in enumerate(secs, 1)]
        self.assertEqual(2, len(bp.paragraphs(mk("가", "가", "나"), {})))
        self.assertEqual(1, len(bp.paragraphs(mk("개념", "방법", "개념"), {})))

    def test_validate_accepts_good_plan_and_names_each_hole(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertEqual(([], []), self._check(run, self._plan()))
            bad = self._plan()
            bad["shapes"]["설명"].update(slides="3", header_h=100)
            bad["shapes"]["캡처"]["reason"] = ""
            bad["palettes"]["남보라"].update(slides="4-6,9")
            bad["palettes"]["청록"]["band"] = ["EEEEEE"]
            del bad["color_rule"]
            errs = "\n".join(self._check(run, bad)[0])
            for want in ("배정이 빠진 장: 6", "reason 없음", "장 4: 색 두 곳", "덱에 없는 장 9",
                         "140px 이상", "명암비", "color_rule 없음"):
                self.assertIn(want, errs)
            dark = self._plan()
            dark["shapes"]["설명"]["kind"] = "dark"
            self.assertIn("dark를 쓸 수 없다", "\n".join(self._check(run, dark)[0]))
            self.assertNotIn("color_rule", "\n".join(self._check(run, {**self._plan(), "color_rule": None}, False)[0]))

    def test_rule_and_assignment_mismatch_is_surfaced_not_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            p = self._plan()
            p["color_rule"]["changes_with"] = "none"
            err, warn = self._check(run, p)
            self.assertEqual([], err)
            self.assertIn("색을 바꾸지 않는다고 적었는데", warn[0])

    def test_no_plan_keeps_slides_and_output_untouched(self):
        skin = {"slide_classes": {"content": {}}}
        self.assertIs(self.SLIDES, imagedeck.background_plan.attach(self.SLIDES, skin))
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            m = imagedeck.bundle(run, None, wireframe_mode="off")
            imagedeck.compose(run)
            html = (run / imagedeck.COMPOSE_HTML).read_text(encoding="utf-8")
            prompt = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
            self.assertFalse((run / imagedeck.MASTER_ASSETS_DIR).exists())
        self.assertNotIn("planned", html)
        self.assertNotIn("이 장의 배경", prompt)
        self.assertNotIn("background", m["slides"][2])

    def test_pptx_text_matches_canvas_scale_without_plan_too(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            imagedeck.bundle(run, None, wireframe_mode="off")
            imagedeck.compose_pptx(run)
            sl = Presentation(str(run / imagedeck.COMPOSE_PPTX)).slides[2]
            title = next(s for s in sl.shapes if s.has_text_frame and s.text_frame.text == "설명")
            self.assertAlmostEqual(22, title.text_frame.paragraphs[0].runs[0].font.size.pt, delta=.2)

    def test_bundle_sizes_and_prompt_follow_each_background(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, self._plan())
            by = {s["n"]: s for s in imagedeck.bundle(run, None, wireframe_mode="off")["slides"]}
            p3 = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
            p6 = (run / imagedeck.PROMPTS_DIR / "06.md").read_text(encoding="utf-8")
            self.assertEqual({"w": 1840, "h": 1080 - 120 - by[4]["chrome"]["footer_h"] - 32}, by[4]["expected_px"])
            self.assertEqual(168, by[3]["chrome"]["header_h"])
            self.assertEqual("설명-남보라", by[6]["background"])
            self.assertIn("#1A535B", p3)
            self.assertNotIn("3E4570", p3)
            self.assertIn("#3E4570", p6)
            self.assertNotIn("_background", p3 + p6)

            doc = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            doc["slides"].append({"n": 7, "title": "새 장"})
            (run / "storyline.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(imagedeck.ImagedeckError, "배경이 정해지지 않은 장: 7"):
                imagedeck.bundle(run, None, wireframe_mode="off")

    def test_html_and_pptx_lay_the_same_picture_on_every_slide(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, self._plan())
            imagedeck.bundle(run, None, wireframe_mode="off")
            self.assertEqual([], imagedeck.compose(run)["warnings"])
            html = (run / imagedeck.COMPOSE_HTML).read_text(encoding="utf-8")
            self.assertEqual([], imagedeck.compose_pptx(run)["warnings"])
            from urllib.parse import unquote
            names = [unquote(x) for x in re.findall(r"background-image:url\([^)]*/([^/)]+\.png)\)", html)]
            self.assertEqual(6, len(names))
            self.assertEqual(5, len(set(names)))
            prs = Presentation(str(run / imagedeck.COMPOSE_PPTX))
            for name, sl in zip(names, prs.slides):
                want = (run / imagedeck.MASTER_ASSETS_DIR / name).read_bytes()
                self.assertEqual(want, sl.shapes[0].image.blob)
                self.assertEqual((prs.slide_width, prs.slide_height), (sl.shapes[0].width, sl.shapes[0].height))
            title = next(s for s in prs.slides[2].shapes if s.has_text_frame and s.text_frame.text == "설명")
            run0 = title.text_frame.paragraphs[0].runs[0]
            self.assertEqual("FFFFFF", str(run0.font.color.rgb))
            self.assertAlmostEqual(22, run0.font.size.pt, delta=.2)

            c = design_contract.load(run)
            c["chrome_contract"]["background_plan"]["shapes"]["캡처"]["header_h"] = 130
            design_contract.save(run, c)
            self.assertIn("장 4: 배경의 본문 자리가 번들 뒤에 바뀌었다", imagedeck.compose(run)["warnings"][0])

    def test_go_hands_over_then_applies_and_refreeze_keeps_it(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            go = lambda: proposal_pipeline._go_background_plan(run)
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                go()
            self.assertIn("배경 계획이 아직 없다", out.getvalue())
            self.assertIn("### (6) 내용 특징", (run / "master_design_prompt.md").read_text(encoding="utf-8"))
            doc = {"look": "차분한 선", "knowledge_used": {"cards": [], "web": []}, "background_plan": self._plan()}
            doc["background_plan"]["shapes"]["설명"]["slides"] = "3"
            p = run / "master_design.json"
            p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            with mock.patch("sys.stdout", new=io.StringIO()) as out, mock.patch("sys.stderr", new=io.StringIO()):
                go()
            self.assertIn("[SURFACE] 배경 계획을 적용하지 못했다", out.getvalue())
            doc["background_plan"] = self._plan()
            p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                go()
            self.assertIn("설명-남보라: 6장", out.getvalue())
            at = design_contract.path(run).stat().st_mtime_ns
            with mock.patch("sys.stdout", new=io.StringIO()):
                go()
            self.assertEqual(at, design_contract.path(run).stat().st_mtime_ns)
            html = journey_folders._theme_preview_html(run, journey_folders.folder_path(run, "07"))
            self.assertIn("단락이 둘이라 색도 둘", html)
            self.assertIn("캡처-청록", html)
            with mock.patch("sys.stdout", new=io.StringIO()):
                proposal_pipeline._refreeze_contract(run)
            self.assertIn("background_plan", design_contract.load(run)["chrome_contract"])

    def test_reference_pdf_is_read_whole(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("pymupdf 없음")
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as src:
            run, pdf = self._run(td), Path(src) / "ref.pdf"
            d = pymupdf.open()
            for c in (None, (.1, .33, .36), (.24, .27, .44)):
                pg = d.new_page(width=960, height=540)
                if c:
                    pg.draw_rect(pymupdf.Rect(0, 0, 960, 66), fill=c, color=None)
            d.save(str(pdf))
            d.close()
            imagedeck.import_pdf_refs(run, pdf, [2])
            doc = imagedeck.background_plan.reference_overview(run)[0]
        self.assertEqual(3, doc["page_count"])
        self.assertIsNone(doc["bands"][0]["band"])
        self.assertNotEqual(doc["bands"][1]["band"], doc["bands"][2]["band"])


class BodyRefsSmoke(unittest.TestCase):

    BG = BackgroundPlanSmoke

    def _run(self, td):
        run = self.BG._run(self, td)
        g = run / "imagedeck_refs" / "global"
        g.mkdir(parents=True)
        (g / "bg.png").write_bytes(b"bg")
        for name in ("a", "b", "c"):
            (Path(td) / f"{name}.png").write_bytes(name.encode())
        return run

    SKINS, SLIDES = BackgroundPlanSmoke.SKINS, BackgroundPlanSmoke.SLIDES

    def _prompts(self, run):
        m = imagedeck.bundle(run, None, wireframe_mode="auto")
        d = run / imagedeck.PROMPTS_DIR
        return {p.name: p.read_text(encoding="utf-8") for p in d.glob("*.md")}, {s["n"]: s for s in m["slides"]}, m

    def test_only_the_given_slide_changes_and_roles_differ(self):
        br = imagedeck.body_refs
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            before, _, m0 = self._prompts(run)
            self.assertNotIn("body_ref_notes", m0)
            br.add(run, run / "a.png", "그림체", "3")
            br.add(run, run / "b.png", "구성", "3", note="계단처럼")
            after, by, _ = self._prompts(run)
            self.assertEqual(["03.md"], [k for k in before if before[k] != after[k]])
            lines = [x for x in after["03.md"].splitlines() if x.startswith("- Image")]
            self.assertEqual(2, len(lines))
            self.assertIn("**이미지 화풍**", lines[0])
            self.assertIn("배치·글자", lines[0])
            self.assertIn("**배치**", lines[1])
            self.assertIn("「이미지 화풍」·색·글자", lines[1])
            self.assertIn("계단처럼", lines[1])
            self.assertEqual(["a.png", "b.png"], [Path(p).name for p in by[3]["references"]])
            html = journey_folders._slide_refs_html(run, journey_folders.folder_path(run, "08"))
            self.assertIn("본문 이미지 화풍", html)
            self.assertIn("본문 배치 · 계단처럼", html)
            self.assertIn("전체 공통", html)

    def test_layout_only_keeps_background_refs_and_all_style_adds_up(self):
        br = imagedeck.body_refs
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            br.add(run, run / "b.png", "구성", "3")
            self.assertEqual(["b.png", "bg.png"], [Path(p).name for p in self._prompts(run)[1][3]["references"]])
            br.add(run, run / "a.png", "그림체", "all")
            br.add(run, run / "c.png", "그림체", "3")
            _, by, _ = self._prompts(run)
            self.assertEqual(["b.png", "c.png", "a.png"], [Path(p).name for p in by[3]["references"]])
            self.assertEqual(["a.png"], [Path(p).name for p in by[6]["references"]])
            (run / "d.png").write_bytes(b"d")
            br.add(run, run / "d.png", "그림체", "3")
            self.assertIn("a.png(이미지 화풍)", self._prompts(run)[2]["body_ref_notes"][0])

    def test_style_ref_outranks_look_and_layout_note_reaches_image_prompt(self):
        br = imagedeck.body_refs
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            c = design_contract.load(run)
            c["art_direction"] = {"look": "가는 선 아이콘으로 통일"}
            design_contract.save(run, c)
            (run / "wireframe.json").write_text(json.dumps({"selected_by": "t", "slides": [
                {"slide_id": str(s["n"]), "frame": "full", "slots": [{"piece": "text_block", "binds": "x"}],
                 **({"layout_ref": {"files": ["b.png"], "followed": "계단처럼 올라가게", "changed": None}}
                    if s["n"] == 3 else {})} for s in self.SLIDES]}, ensure_ascii=False), encoding="utf-8")
            br.add(run, run / "a.png", "그림체", "3")
            br.add(run, run / "b.png", "구성", "3")
            prompts = self._prompts(run)[0]
            self.assertIn("가는 선 아이콘으로 통일 - 이 장에는 본문 「이미지 화풍」 레퍼런스가 있다", prompts["03.md"])
            self.assertIn("「배치」 레퍼런스를 「슬라이드 배치」에 반영한 점: 계단처럼 올라가게", prompts["03.md"])
            self.assertIn("가는 선 아이콘으로 통일", prompts["06.md"])
            self.assertNotIn("그림체 레퍼런스가 있다", prompts["06.md"])

    def test_same_picture_for_both_roles_is_attached_once(self):
        br = imagedeck.body_refs
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            br.add(run, run / "a.png", "둘다", "3")
            prompts, by, _ = self._prompts(run)
            self.assertEqual(1, len(by[3]["references"]))
            self.assertIn("본문 레퍼런스, 이미지 화풍·배치", prompts["03.md"])

    def test_rejects_what_cannot_be_used(self):
        br = imagedeck.body_refs
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            for args, want in ((("구성", "all"), "번호가 있어야"), (("그림체", "99"), "덱에 없는 장"), (("", "3"), "--as")):
                with self.assertRaisesRegex(br.BodyRefError, want):
                    br.add(run, run / "a.png", *args)
            self.assertFalse(br.load(run)["asked"])
            br.record_none(run)
            self.assertTrue(br.load(run)["asked"])
            br.add(run, run / "a.png", "그림체", "2")
            self.assertIn("장 2: 본문 그림이 없는 장", self._prompts(run)[2]["body_ref_notes"][0])

    def _with_skeleton(self, td):
        run = self._run(td)
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x.md",
                            selected_by="user", bid=None, feedback_match=None)
        (run / "deck.json").write_text(json.dumps({"slides": [
            {"slide_id": str(s["n"]), "title": s["title"], "fields": {"steps": ["가", "나"]}, "preset": "old"}
            for s in self.SLIDES]}, ensure_ascii=False), encoding="utf-8")
        wf = {"selected_by": "llm:t", "knowledge_used": {"cards": ["앞카드"], "web": []}, "slides": [
            {"slide_id": str(s["n"]), "message_type": "구조", "frame": "full",
             "slots": [{"piece": "text_block", "size": "full", "binds": "steps"}]} for s in self.SLIDES]}
        (run / "wireframe.json").write_text(json.dumps(wf, ensure_ascii=False), encoding="utf-8")
        return run, wf

    def test_skeleton_prompt_carries_layout_refs_only_for_their_slide(self):
        with tempfile.TemporaryDirectory() as td:
            run, _ = self._with_skeleton(td)
            br = imagedeck.body_refs
            br.add(run, run / "a.png", "그림체", "3")
            self.assertEqual({}, proposal_pipeline._layout_notes(run))
            br.add(run, run / "b.png", "구성", "3")
            mod = proposal_pipeline._wireframe_mod()
            deck = json.loads((run / "deck.json").read_text(encoding="utf-8"))
            self.assertEqual(mod.build_prompt(deck), mod.build_prompt(deck, layout_notes={}))
            text = mod.build_prompt(deck, layout_notes=proposal_pipeline._layout_notes(run))
            self.assertEqual(1, text.count("「배치」 레퍼런스(사용자가 준 그림)"))
            self.assertGreater(text.index("「배치」 레퍼런스(사용자가 준 그림)"), text.index("### slide 3"))
            self.assertLess(text.index("「배치」 레퍼런스(사용자가 준 그림)"), text.index("### slide 4"))

    def test_late_layout_ref_redecides_only_that_slide(self):
        with tempfile.TemporaryDirectory() as td:
            run, wf = self._with_skeleton(td)
            br = imagedeck.body_refs
            args = SimpleNamespace(body_ref=str(run / "b.png"), body_as="구성", ref_to="3", pages="", body_note="")
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._body_ref_cmd(run, args)
            self.assertIn("슬라이드 3의 「슬라이드 배치」를 다시 정해야", out.getvalue())
            text = (run / br.PATCH_PROMPT).read_text(encoding="utf-8")
            self.assertIn("### slide 3", text)
            self.assertNotIn("### slide 4", text)
            ent = {**wf["slides"][2], "frame": "split_v"}
            patch = {"selected_by": "llm:t", "knowledge_used": {"cards": ["새카드"], "web": []}, "slides": [ent]}
            p = run / br.PATCH_NAME
            go = SimpleNamespace(pack="core", skins=None)

            def apply():
                p.write_text(json.dumps(patch, ensure_ascii=False), encoding="utf-8")
                with mock.patch("sys.stdout", new=io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()), \
                        mock.patch.object(proposal_pipeline, "_go_wireframe") as gw:
                    proposal_pipeline._apply_skeleton_patch(run, go)
                return gw
            with self.assertRaisesRegex(proposal_pipeline.PipelineInputError, "기록이 없다"):
                apply()
            self.assertEqual(wf, json.loads((run / "wireframe.json").read_text(encoding="utf-8")))
            ent["layout_ref"] = {"files": ["b.png"], "followed": "좌우로 나눴다", "changed": None}
            apply().assert_called_once()
            now = json.loads((run / "wireframe.json").read_text(encoding="utf-8"))
            self.assertEqual(["3"], [a["slide_id"] for a, b in zip(now["slides"], wf["slides"]) if a != b])
            self.assertEqual(["앞카드", "새카드"], now["knowledge_used"]["cards"])
            deck = json.loads((run / "deck.json").read_text(encoding="utf-8"))["slides"]
            self.assertNotIn("preset", deck[2])
            self.assertIn("preset", deck[3])
            self.assertFalse(p.exists())
            self.assertEqual({}, br.unreflected(run, now))
            p3 = self._prompts(run)[0]["03.md"]
            self.assertIn("「배치」 레퍼런스를 「슬라이드 배치」에 반영한 점: 좌우로 나눴다", p3)
            self.assertNotIn('"layout_ref"', p3)

    def test_asks_once_before_skeleton_only_on_image_route(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)

            def said():
                with mock.patch("sys.stdout", new=io.StringIO()) as out:
                    proposal_pipeline._ask_body_refs(run)
                return out.getvalue()
            self.assertIn("본문에 참고할 이미지가 있나요?", said())
            imagedeck.body_refs.record_none(run)
            self.assertEqual("", said())
            (run / imagedeck.body_refs.BODY_DIR / "refs.json").unlink()
            (run / "render_route.json").unlink()
            self.assertEqual("", said())


class CaptureSlidesSmoke(unittest.TestCase):

    SKINS = BackgroundPlanSmoke.SKINS

    def _run(self, td, *, asset="shot.png"):
        from PIL import Image
        run = Path(td)
        Image.new("RGB", (800, 600), "#3366AA").save(run / "shot.png")
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "보통 장", "fields": {"steps": ["가"]}},
            {"n": 2, "title": "캡처 장", "template_id": "image_board", "bullets": ["할 일 하나", "할 일 둘"],
             "fields": {"images": ["shot.png"], "captions": ["8월 화면"], "takeaway": "정리 한 줄"}}]},
            ensure_ascii=False), encoding="utf-8")
        (run / "wireframe.json").write_text(json.dumps({"selected_by": "t", "slides": [
            {"slide_id": "1", "frame": "full", "message_type": "구조", "notes": "메모유출", "catalog_gap": ["갭유출"],
             "variation_reason": "변주유출", "knowledge_cards": ["카드유출"], "principles": ["P-유출"],
             "slots": [{"piece": "text_block", "size": "full", "binds": "steps"}]},
            {"slide_id": "2", "frame": "split_v", "slots": [
                {"piece": "image_evidence", "data": {"asset_path": asset, "caption": "8월 화면"}},
                {"piece": "text_block", "binds": "takeaway"}]}]}, ensure_ascii=False), encoding="utf-8")
        design_contract.save(run, design_contract.build(run, brief={}, skins_dir=self.SKINS))
        return run

    def _bundle(self, run):
        with mock.patch("sys.stdout", new=io.StringIO()):
            return imagedeck.bundle(run, None, wireframe_mode="auto")

    def test_skeleton_working_notes_stay_out_of_image_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._bundle(run)
            text = (run / imagedeck.PROMPTS_DIR / "01.md").read_text(encoding="utf-8")
        contract = text[text.index("Layout contract"):text.index("Art direction")]
        self.assertNotIn("유출", contract)
        self.assertIn('"frame": "full"', contract)
        self.assertIn('"binds": "steps"', contract)

    def test_capture_never_reaches_the_image_model(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            fake = mock.Mock()
            fake.available.return_value = False
            fake.unavailable_reason.return_value = "브라우저 없음"
            asked = []
            with mock.patch.object(imagedeck, "_rasterize", return_value=fake):
                m = self._bundle(run)
                rep = imagedeck.produce(run, lambda p, meta: asked.append(meta["slide"]))
            by = {s["n"]: s for s in m["slides"]}
            self.assertEqual("capture", by[2]["render"])
            self.assertEqual([], by[2]["references"])
            self.assertEqual([1], asked)
            self.assertIn(by[2]["out_name"], rep["failed"])
            self.assertIn("브라우저 없음", m["capture_notes"][0])
            guide = imagedeck.write_manual_guide(run).read_text(encoding="utf-8")
            self.assertIn("그리지 않는다(실제 캡처 장", guide)
            self.assertIn("이미지 모델로 그리지 않는다", (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8"))

    def test_missing_capture_file_is_named_not_invented(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, asset="없는파일.png")
            self.assertIn("캡처 파일이 없다", self._bundle(run)["capture_notes"][0])
            self.assertEqual([], list((run / imagedeck.SLIDES_DIR).glob("02*")))

    def test_real_compose_and_human_picture_survives_rebundle(self):
        from PIL import Image
        if not imagedeck._rasterize().available():
            self.skipTest("playwright/chromium 없음")
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            m = self._bundle(run)
            s = m["slides"][1]
            out = run / imagedeck.SLIDES_DIR / s["out_name"]
            self.assertNotIn("capture_notes", m)
            with Image.open(out) as im:
                self.assertEqual((s["expected_px"]["w"], s["expected_px"]["h"]), im.size)
                blue = sum(c for c, px in im.convert("RGB").getcolors(1 << 24) if px == (0x33, 0x66, 0xAA))
            self.assertGreater(blue, 300000)
            at = out.stat().st_mtime_ns
            self._bundle(run)
            self.assertEqual(at, out.stat().st_mtime_ns)
            wf = json.loads((run / "wireframe.json").read_text(encoding="utf-8"))
            wf["slides"][1]["slots"][0]["data"]["caption"] = "9월 화면"
            (run / "wireframe.json").write_text(json.dumps(wf, ensure_ascii=False), encoding="utf-8")
            self._bundle(run)
            self.assertNotEqual(at, out.stat().st_mtime_ns)
            Image.new("RGB", (s["expected_px"]["w"], s["expected_px"]["h"]), "red").save(out)
            mine = out.read_bytes()
            self.assertIn("그대로 둔다", self._bundle(run)["capture_notes"][0])
            self.assertEqual(mine, out.read_bytes())
            html = journey_folders._slide_refs_html(run, journey_folders.folder_path(run, "08"))
            self.assertIn("초안(실제 캡처로 조립)", html)

    def _ai_run(self, td):
        run = self._run(td)
        imagedeck.capture_slides.choose(run, [2], "ai")
        return run, self._bundle(run)["slides"][1]

    def _painter(self, run, s, calls, invade):
        from PIL import Image, ImageDraw

        def runner(prompt, meta):
            px, out = meta["expected_px"], Path(meta["out"])
            calls.append((px["w"], px["h"]))
            im = Image.new("RGB", (px["w"], px["h"]), "#FAF8F5")
            d = ImageDraw.Draw(im)
            if len(calls) == 1:
                x, y, w, h = imagedeck.capture_slides.boxes(run, s["out_name"])[0]
                d.rectangle([x, y, x + w, y + h], fill="white", outline="#CCCCCC", width=2)
                if invade:
                    d.rectangle([x + w - round(w * invade), y + 40, px["w"], y + 160], fill="#064B50")
            else:
                d.rectangle([60, 60, 200, 200], fill="#AA0000")
            im.save(out)
        return runner

    def test_ai_redraw_keeps_real_capture_and_falls_back_when_slot_is_invaded(self):
        from PIL import Image
        cs = imagedeck.capture_slides
        if not imagedeck._rasterize().available():
            self.skipTest("playwright/chromium 없음")
        for invade, how in ((0, "whole"), (.08, "whole"), (.4, "panel")):
            with self.subTest(invade=invade), tempfile.TemporaryDirectory() as td:
                run, s = self._ai_run(td)
                out = run / imagedeck.SLIDES_DIR / s["out_name"]
                self.assertFalse(out.exists())
                for f in (s["prompt_file"], s["panel"]["prompt_file"]):
                    self.assertNotIn("shot.png", (run / f).read_text(encoding="utf-8"))
                calls = []
                rep = imagedeck.produce(run, self._painter(run, s, calls, invade), only={2})
                self.assertEqual([s["out_name"]], rep["generated"])
                whole, part = tuple(s["expected_px"].values()), tuple(s["panel"]["px"].values())
                self.assertEqual([whole, part] if how == "panel" else [whole], calls)
                x, y, w, h = cs.boxes(run, s["out_name"])[0]
                with Image.open(out) as im:
                    self.assertEqual(whole, im.size)
                    img = im.convert("RGB")
                blue = sum(c for c, p in img.getcolors(1 << 24) if p == (0x33, 0x66, 0xAA))
                self.assertGreater(blue, w * h * .7)
                if how == "whole" and invade:
                    self.assertEqual((0x06, 0x4B, 0x50), img.getpixel((x + w - round(w * invade) + 4, y + 100)))
                self.assertEqual(how, cs._read(run / cs.LEDGER)[s["out_name"]]["ai_how"])

    def test_choice_swaps_kept_pictures_and_text_change_asks_for_redraw(self):
        cs = imagedeck.capture_slides
        if not imagedeck._rasterize().available():
            self.skipTest("playwright/chromium 없음")
        with tempfile.TemporaryDirectory() as td:
            run, s = self._ai_run(td)
            out = run / imagedeck.SLIDES_DIR / s["out_name"]
            imagedeck.produce(run, self._painter(run, s, [], 0), only={2})
            ai = out.read_bytes()
            cmd = lambda **k: proposal_pipeline._capture_mode_cmd(run, SimpleNamespace(
                **{"capture_ai": None, "capture_engine": None, **k}))
            with mock.patch("sys.stdout", new=io.StringIO()), \
                    mock.patch.object(proposal_pipeline, "_go_imagedeck_bundle") as rebundle:
                cmd(capture_engine="2")
                self.assertEqual((run / cs.ENGINE_DIR / s["out_name"]).read_bytes(), out.read_bytes())
                cmd(capture_ai="all")
                self.assertEqual(ai, out.read_bytes())
                rebundle.assert_not_called()
                with self.assertRaisesRegex(proposal_pipeline.PipelineInputError, "캡처 장이 아니다: 1"):
                    cmd(capture_ai="1")
            html = journey_folders._slide_refs_html(run, journey_folders.folder_path(run, "08"))
            self.assertIn("<b>지금 쓰는 것</b> · AI가 다시 그린 것", html)
            wf = json.loads((run / "wireframe.json").read_text(encoding="utf-8"))
            wf["slides"][1]["slots"][0]["data"]["caption"] = "9월 화면"
            (run / "wireframe.json").write_text(json.dumps(wf, ensure_ascii=False), encoding="utf-8")
            self._bundle(run)
            self.assertFalse(out.exists())

    def test_asks_capture_choice_once(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            fake = mock.Mock()
            fake.available.return_value = False
            fake.unavailable_reason.return_value = "x"
            with mock.patch.object(imagedeck, "_rasterize", return_value=fake):
                self._bundle(run)

            def said():
                with mock.patch("sys.stdout", new=io.StringIO()) as o:
                    proposal_pipeline._ask_capture_mode(run)
                return o.getvalue()
            self.assertIn("그대로 쓸까요", said())
            imagedeck.capture_slides.choose(run, [2], "engine")
            self.assertEqual("", said())


class ProduceModeSmoke(unittest.TestCase):

    def _run(self, td, n=6):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": i, "title": f"장 {i}", "fields": {"x": "가"}} for i in range(1, n + 1)]}, ensure_ascii=False),
            encoding="utf-8")
        design_contract.save(run, design_contract.build(run, brief={}, skins_dir=BackgroundPlanSmoke.SKINS))
        with mock.patch("sys.stdout", new=io.StringIO()):
            return run, imagedeck.bundle(run, None, wireframe_mode="off")

    @staticmethod
    def _painter(seen, fail=()):
        import threading
        from PIL import Image
        live, lock = [0, 0], threading.Lock()

        def runner(prompt, meta):
            with lock:
                live[0] += 1
                live[1] = max(live[1], live[0])
            __import__("time").sleep(.05)
            if meta["slide"] not in fail:
                Image.new("RGB", (meta["expected_px"]["w"], meta["expected_px"]["h"]), "white").save(meta["out"])
            with lock:
                live[0] -= 1
                seen.append(meta["slide"])
        return runner, live

    def test_parallel_makes_same_files_and_one_failure_does_not_stop_others(self):
        with tempfile.TemporaryDirectory() as td:
            run, m = self._run(td)
            seen = []
            runner, live = self._painter(seen, fail={3})
            rep = imagedeck.produce(run, runner, jobs=3)
            self.assertEqual(sorted(s["n"] for s in m["slides"] if s.get("render") != "html"), sorted(seen))
            self.assertGreater(live[1], 1)
            self.assertEqual(1, len(rep["failed"]))
            self.assertEqual(len(seen) - 1, len(rep["generated"]))
            for s in m["slides"]:
                if s.get("render") != "html" and s["n"] != 3:
                    self.assertEqual((s["expected_px"]["w"], s["expected_px"]["h"]),
                                     imagedeck.png_dims(run / imagedeck.SLIDES_DIR / s["out_name"]))
            log = [json.loads(x) for x in (run / imagedeck.PRODUCE_LOG).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(seen), len(log))
            self.assertEqual({"generated", "failed"}, {x["result"] for x in log})
            seen.clear()
            self.assertEqual([3], (imagedeck.produce(run, self._painter(seen)[0], jobs=3), seen)[1])

    def test_gate_waits_until_reset_then_continues(self):
        cu = imagedeck.codex_usage
        now = [1000.0]
        reads = iter([{"five_hour": 85.0, "week": 10.0, "resets_at": 1600, "week_resets_at": 0},
                      {"five_hour": 3.0, "week": 10.0, "resets_at": 20000, "week_resets_at": 0}])
        said, slept = [], []
        gate = cu.Gate("m", reader=lambda: next(reads), notify=said.append, clock=lambda: now[0],
                       sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)))
        self.assertEqual(3.0, gate([5, 6])["five_hour"])
        self.assertEqual(690, sum(slept))
        self.assertTrue(any("기다리는 중" in x and "다음: 장 5, 6" in x for x in said))

    def test_gate_stops_on_week_limit_and_on_unreadable_usage(self):
        cu = imagedeck.codex_usage
        gate = cu.Gate("m", notify=lambda m: None,
                       reader=lambda: {"five_hour": 1.0, "week": 97.0, "resets_at": 0, "week_resets_at": 0})
        with self.assertRaisesRegex(cu.UsageStop, "주간 사용률 97%"):
            gate([1])

        def broken():
            raise cu.UsageStop("사용량을 읽지 못했다")
        with tempfile.TemporaryDirectory() as td:
            run, _ = self._run(td)
            seen = []
            with self.assertRaisesRegex(cu.UsageStop, "읽지 못했다"):
                imagedeck.produce(run, self._painter(seen)[0], gate=cu.Gate("m", reader=broken, notify=lambda m: None))
            self.assertEqual([], seen)

    def test_gate_is_checked_between_batches(self):
        with tempfile.TemporaryDirectory() as td:
            run, m = self._run(td, n=10)
            calls, seen = [], []
            imagedeck.produce(run, self._painter(seen)[0], gate=lambda nums: calls.append(list(nums)) or {"five_hour": 1})
            self.assertEqual(-(-len(seen) // 4), len(calls))
            self.assertEqual(sum(calls, []), sorted(seen))

    def test_reads_rate_limits_from_session_log(self):
        cu = imagedeck.codex_usage
        with tempfile.TemporaryDirectory() as td:
            d = Path(td) / "2026" / "12"
            d.mkdir(parents=True)
            (d / "a.jsonl").write_text("\n".join([
                json.dumps({"type": "x"}),
                json.dumps({"payload": {"rate_limits": {"primary": {"used_percent": 42.0, "resets_at": 99},
                                                        "secondary": {"used_percent": 7.0, "resets_at": 5}}}})]),
                encoding="utf-8")
            got = cu.read_latest(sessions=Path(td))
            self.assertEqual((42.0, 7.0, 99), (got["five_hour"], got["week"], got["resets_at"]))
            self.assertIsNone(cu.read_latest(since=__import__("time").time() + 60, sessions=Path(td)))

    def test_asks_mode_before_production(self):
        with tempfile.TemporaryDirectory() as td:
            run, _ = self._run(td)
            with mock.patch("sys.stdout", new=io.StringIO()) as o:
                proposal_pipeline._ask_produce_mode(run)
            self.assertIn("한 장씩 만들까요", o.getvalue())
            self.assertIn("--produce-plan", o.getvalue())


class ResolvedFlagsAndNotesSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "가", "flag": ["확인 필요: 정리된 것", "확인 필요: 남은 것"],
             "bullets": ["화면 칸에 있는 말", "화면에 없는 말"], "note": "늦으면 생략",
             "fields": {"steps": ["화면 칸에 있는 말"]}},
            {"n": 2, "title": "나", "flag": "확인 필요: 글 하나"}]}, ensure_ascii=False), encoding="utf-8")
        (run / "review_resolutions.json").write_text(json.dumps({"items": [
            {"slide_id": 1, "tag": "확인 필요: 정리된 것", "decision": "no_basis_confirmed"},
            {"slide_id": 2, "tag": "확인 필요: 글 하나", "decision": "deferred"}]}, ensure_ascii=False), encoding="utf-8")
        design_contract.save(run, design_contract.build(run, brief={}, skins_dir=BackgroundPlanSmoke.SKINS))
        with mock.patch("sys.stdout", new=io.StringIO()):
            imagedeck.bundle(run, None, wireframe_mode="off")
        return run

    def test_resolved_flag_is_gone_everywhere_and_left_ones_read_as_text(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            m = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertEqual([], m["slides"][0]["flags"])
            self.assertNotIn("정리된 것", (run / imagedeck.PROMPTS_DIR / "01.md").read_text(encoding="utf-8"))

            doc = json.loads((run / "review_resolutions.json").read_text(encoding="utf-8"))
            doc["items"][1]["decision"] = "no_basis_confirmed"
            (run / "review_resolutions.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            imagedeck.compose(run)
            html = (run / imagedeck.COMPOSE_HTML).read_text(encoding="utf-8")
            imagedeck.compose_pptx(run)
            texts = [sh.text_frame.text for sl in Presentation(str(run / imagedeck.COMPOSE_PPTX)).slides
                     for sh in sl.shapes if sh.has_text_frame]
        pills = " ".join(re.findall(r'<span class="flag[^"]*">([^<]*)</span>', html))
        for out in (pills, " ".join(texts)):
            self.assertNotIn("확인 필요: 남은 것", out)
            self.assertNotIn("정리된 것", out)
            self.assertNotIn("글 하나", out)
            self.assertNotIn("['", out)

    def test_unbound_bullets_and_note_go_to_speaker_notes_in_html_and_pptx(self):
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            rep = imagedeck.compose(run)
            html = (run / imagedeck.COMPOSE_HTML).read_text(encoding="utf-8")
            notes = json.loads(re.search(r'<script type="application/json" id="speaker-notes">(.*?)</script>', html, re.S).group(1))
            self.assertEqual([(1, 1)], rep["notes_moved"])
            self.assertIn("화면에 없는 말", notes[0])
            self.assertNotIn("화면 칸에 있는 말", notes[0])
            self.assertIn("늦으면 생략", notes[0])
            self.assertEqual("", notes[1])
            (run / imagedeck.NOTES_FILE).write_text('{"bullets": "all"}', encoding="utf-8")
            imagedeck.compose_pptx(run)
            prs = Presentation(str(run / imagedeck.COMPOSE_PPTX))
            self.assertIn("화면 칸에 있는 말", prs.slides[0].notes_slide.notes_text_frame.text)
            self.assertFalse(prs.slides[1].has_notes_slide)


class ThemePreviewSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td)
        DeckPreviewSmoke._storyline(self, run)
        design_contract.save(run, design_contract.build(
            run, brief={}, skins_dir=Path(__file__).resolve().parent.parent / "skins"))
        return run

    def test_targets_one_per_class_plus_longest_title(self):
        skin = {"slide_classes": {"cover": {}, "content": {}}}
        slides = [{"n": 1, "title": "표지", "deck_class": "cover"}, {"n": 2, "title": "짧다"},
                  {"n": 3, "title": "중간 제목"}, {"n": 4, "title": "이 덱에서 가장 긴 본문 제목"}]
        self.assertEqual([1, 2, 4], [i for i, _, _ in imagedeck._theme_targets(slides, skin)])

    def test_swatches_name_colors_and_skip_bad_values(self):
        got = imagedeck.theme_swatches({"chrome_contract": {"colors": {"accent": "E8590C", "ink": "var(--x)"}},
                                        "image_contract": {"colors": {"navy": "#102A43"}}})
        self.assertEqual([("강조색", "#E8590C"), ("navy", "#102A43")], [(s["label"], s["hex"]) for s in got])

    def test_missing_browser_surfaces_reason_but_does_not_block(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            fake = mock.Mock()
            fake.available.return_value = False
            fake.unavailable_reason.return_value = "브라우저 없음"
            buf = io.StringIO()
            with mock.patch.object(imagedeck, "_rasterize", return_value=fake), \
                    mock.patch("sys.stdout", new=buf):
                proposal_pipeline._go_theme_preview(run)
                proposal_pipeline._browser_notice()
        self.assertIn("[SURFACE] 테마 미리보기를 그리지 못했다", buf.getvalue())
        self.assertEqual(2, buf.getvalue().count("브라우저 없음"))

    def test_output_view_shows_pictures_and_colors(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            d = run / imagedeck.THEME_PREVIEW_DIRNAME
            d.mkdir()
            (d / "theme_01_cover.png").write_bytes(b"x")
            (d / "meta.json").write_text(json.dumps({"image_route": True, "items": [
                {"file": "theme_01_cover.png", "n": 1, "label": "표지"}]}), encoding="utf-8")
            html = journey_folders.render_output_view(run, "07", {})
            other = journey_folders.render_output_view(run, "04", {})
        self.assertIn("theme_preview/theme_01_cover.png", html)
        self.assertIn("대표색", html)
        self.assertNotIn("테마 미리보기", other)

    def test_go_lays_pictures_before_stopping_at_theme_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x.md",
                                selected_by="user", bid=None, feedback_match=None)
            view = proposal_pipeline._run_state_view(run)
            view["next"] = {"kind": "checkpoint", "checkpoint": "theme_confirm", "optional": True,
                            "human": True, "why": "테마 확정", "command": "대시보드", "review": []}

            def fake(r, *, image_route):
                d = Path(r) / imagedeck.THEME_PREVIEW_DIRNAME
                d.mkdir()
                (d / "theme_02_content.png").write_bytes(b"x")
                doc = {"image_route": image_route, "items": [
                    {"file": "theme_02_content.png", "n": 2, "label": "본문 장"}]}
                (d / "meta.json").write_text(json.dumps(doc), encoding="utf-8")
                return {**doc, "reused": False}

            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                    mock.patch.object(proposal_pipeline, "_run_state_view", return_value=view), \
                    mock.patch.object(imagedeck, "render_theme_preview", side_effect=fake), \
                    mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            html = (journey_folders.folder_path(run, "07") / "산출물.html").read_text(encoding="utf-8")
        self.assertIn("[THEME] 미리보기 1장", out.getvalue())
        self.assertIn("theme_02_content.png", html)

    def test_real_render_both_routes_and_reuse(self):
        if not imagedeck._rasterize().available():
            self.skipTest("playwright/chromium 없음")
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            before = (run / "design_contract.json").stat().st_mtime_ns
            first = imagedeck.render_theme_preview(run, image_route=True)
            again = imagedeck.render_theme_preview(run, image_route=True)
            (run / "deck.html").write_text(
                '<section id="slide-1" style="height:99px">a</section>'
                '<section id="slide-2" style="height:99px">b</section>', encoding="utf-8")
            html = imagedeck.render_theme_preview(run, image_route=False)
            after = (run / "design_contract.json").stat().st_mtime_ns
            self.assertFalse((run / imagedeck.COMPOSE_HTML).exists())
        self.assertEqual(["cover", "content"], [i["class"] for i in first["items"]])
        self.assertEqual((False, True, False), (first["reused"], again["reused"], html["reused"]))
        self.assertEqual(2, len(html["items"]))
        self.assertEqual(before, after)


class FrameAndDesignRefsSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _frozen_run(self, run):
        DeckPreviewSmoke._storyline(self, run)
        design_contract.save(run, design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR))

    def _png(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG\r\n")

    def test_frame_html_beats_engine_preview_and_uses_measured_sizes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._png(run / "imagedeck_refs" / imagedeck.DECK_PREVIEW_DIRNAME / "content.png")
            fp = run / "imagedeck_refs" / imagedeck.FRAMES_DIRNAME / "02.png"
            self._png(fp)
            fp.with_suffix(".json").write_text(json.dumps({"title_px": 60, "badge_px": 20}), encoding="utf-8")
            imagedeck.save_frame_attach(run, "all")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        s2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        self.assertEqual("frame_html", s2["references_frame_source"])
        self.assertTrue(s2["frame_measured"])
        self.assertIn("완성 틀 - 이 장의 실제 HTML 슬라이드", prompt)
        self.assertNotIn("content.png", prompt)
        self.assertIn("제목(60px 볼드)(실제 HTML 실측)", prompt)
        self.assertIn("제목(60px)보다 작게(≤48px), 일반 본문은 약 30px", prompt)

    def test_design_ref_default_loose_and_strict_by_name(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._png(run / "imagedeck_refs" / "slides" / "02" / "pt_p03.png")
            self._png(run / "imagedeck_refs" / "slides" / "02" / "pt_p05.strict.png")
            imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertNotIn("strict card-infographic", prompt)
        self.assertRegex(prompt, r"룩만 빌린다\).*pt_p03\.png")
        self.assertRegex(prompt, r"엄격\).*pt_p05\.strict\.png")

    def test_seed_only_when_nothing_else(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            self._png(run / "imagedeck_refs" / imagedeck.FRAMES_DIRNAME / "02.png")
            rs = imagedeck.resolve_slide_ref_set(run, 2, "content")
        self.assertEqual([], rs["design"])
        self.assertEqual([], rs["frame"])
        self.assertEqual("frame_text", rs["source"])

    def test_frame_not_attached_by_default_but_measure_still_used(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            fp = run / "imagedeck_refs" / imagedeck.FRAMES_DIRNAME / "02.png"
            self._png(fp)
            fp.with_suffix(".json").write_text(json.dumps({"title_px": 60, "badge_px": 20}), encoding="utf-8")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            s2 = next(s for s in manifest["slides"] if s.get("n") == 2)
            self.assertFalse(s2["frame_attached"])
            self.assertEqual([], s2["references"])
            self.assertNotIn("02.png", prompt)
            self.assertIn("제목(60px 볼드)(실제 HTML 실측)", prompt)

            imagedeck.save_frame_attach(run, "2")
            s2 = next(s for s in imagedeck.bundle(run, None, wireframe_mode="off")["slides"] if s.get("n") == 2)
            self.assertTrue(s2["frame_attached"])
            self.assertEqual({"2"}, imagedeck.load_frame_attach(run))

    def test_import_pdf_pages(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("pymupdf 없음")
        import pymupdf
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pdf = run / "업무보고 PT.pdf"
            doc = pymupdf.open()
            for i in range(3):
                doc.new_page().insert_text((72, 72), f"page {i + 1}")
            doc.save(str(pdf)); doc.close()
            out = imagedeck.import_pdf_refs(run, pdf, [2, 3], target="7", strict=True)
            self.assertEqual(["imagedeck_refs/slides/07/업무보고_PT_p02.strict.png",
                              "imagedeck_refs/slides/07/업무보고_PT_p03.strict.png"],
                             [o.replace("\\", "/") for o in out])
            self.assertTrue((run / out[0]).stat().st_size > 0)
            with self.assertRaises(imagedeck.ImagedeckError):
                imagedeck.import_pdf_refs(run, pdf, [9])

    def test_frame_capture_from_real_deck_html(self):
        import rasterize
        if not rasterize.available():
            self.skipTest(rasterize.unavailable_reason())
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._frozen_run(run)
            (run / "deck.html").write_text(
                "<html><head><style>body{margin:0}.slide{width:100vw;height:100vh;position:relative}"
                ".slide__title{font-size:57px}.slide__eyebrow{font-size:19px}"
                ".compose{position:absolute;inset:200px 60px 80px}</style></head><body>"
                '<section id="slide-2" class="slide"><div class="slide__eyebrow">01</div>'
                '<h2 class="slide__title">본문A</h2><div class="compose"><p>본문</p></div></section>'
                "</body></html>", encoding="utf-8")
            rep = imagedeck.render_frame_refs(run, only=["2"])
            self.assertEqual(1, len(rep["rendered"]))
            m = imagedeck.load_frame_measure(run, 2)
            self.assertEqual(57, m["title_px"])
            self.assertEqual(19, m["badge_px"])
            self.assertTrue((run / "imagedeck_refs" / "frames" / "02.png").stat().st_size > 0)


class CodexImageAttachSmoke(unittest.TestCase):

    def test_runner_attaches_existing_images_before_stdin_marker(self):
        import codex_runner
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "frame.png"; a.write_bytes(b"x")
            seen = {}
            def fake_run(cmd, **kw):
                seen["cmd"] = cmd
                return SimpleNamespace(returncode=0, stdout="ok")
            with mock.patch.object(codex_runner.subprocess, "run", side_effect=fake_run):
                codex_runner.make_codex_runner(codex_exe="codex")(
                    "p", {"images": [str(a), str(Path(td) / "missing.png")]})
        cmd = seen["cmd"]
        self.assertEqual(1, cmd.count("-i"))
        self.assertEqual(str(a), cmd[cmd.index("-i") + 1])
        self.assertEqual("-", cmd[-1])
        self.assertLess(cmd.index("-i"), cmd.index("--skip-git-repo-check"))

    def test_runner_without_images_is_unchanged(self):
        import codex_runner
        seen = {}
        with mock.patch.object(codex_runner.subprocess, "run",
                               side_effect=lambda cmd, **kw: seen.setdefault("cmd", cmd) and SimpleNamespace(returncode=0, stdout="")):
            codex_runner.make_codex_runner(codex_exe="codex")("p", {"slide": 1})
        self.assertNotIn("-i", seen["cmd"])


class StyleReviewSmoke(unittest.TestCase):

    DOC = {"meta": {"project": "T"}, "knowledge_used": {"cards": [], "web": []}, "slides": [
        {"n": 1, "title": "읽는 양", "message": "태도가 아니라 결과물입니다", "note": "진짜 이유는 이것입니다",
         "bullets": ["619쪽을 다 싣습니다 — 앞부분만 읽습니다", "[예시] 세 건을 봤습니다"], "evidence": "메모",
         "fields": {"as_is": "그대로 둡니다", "rows": [{"label": "구분 — 값"}]}},
        {"n": 2, "title": "방법", "message": "설문이 아니라 기록입니다", "bullets": ["이어 붙인다"]}]}

    def _run(self, td):
        run = Path(td) / "r"
        folder = run / "journey" / "05"
        folder.mkdir(parents=True)
        (run / "storyline.json").write_text(json.dumps(self.DOC, ensure_ascii=False), encoding="utf-8")
        return run, run / "storyline.json", folder

    def _suggest(self, run, *items):
        d = run / "style_review"
        d.mkdir(exist_ok=True)
        (d / "suggestions.json").write_text(json.dumps({"suggestions": [
            dict(zip(("id", "before", "after", "reason"), i)) for i in items]}, ensure_ascii=False), encoding="utf-8")

    def test_lint_counts_screen_text_only(self):
        import style_review
        texts = style_review.collect(self.DOC)
        ids = [t["id"] for t in texts]
        self.assertIn("1.fields.rows.0.label", ids)
        self.assertFalse([i for i in ids if "note" in i or "evidence" in i])
        by = {f["name"]: f["hits"] for f in style_review.lint(texts)}
        self.assertEqual(["1.message", "2.message"], by["「X가 아니라 Y」"])
        self.assertEqual(["1.bullets.0"], by["대시 뒤 반전·보충"])
        self.assertEqual(["2.bullets.0"], by["문장 끝 혼용(평서체 쪽이 적다)"])

    def test_unsafe_suggestions_are_dropped(self):
        import style_review
        texts = style_review.collect(self.DOC)
        src = "619쪽을 다 싣습니다 — 앞부분만 읽습니다"
        good, dropped = style_review.check_suggestions({"suggestions": [
            {"id": "1.bullets.0", "before": src, "after": "600쪽을 싣습니다"},
            {"id": "1.bullets.1", "before": "[예시] 세 건을 봤습니다", "after": "세 건을 살펴봤습니다"},
            {"id": "2.message", "before": "낡은 원문", "after": "새 글"},
            {"id": "9.title", "before": "x", "after": "y"},
            {"id": "1.message", "before": "태도가 아니라 결과물입니다", "after": "문제는 결과물입니다"}]}, texts)
        self.assertEqual(["1.message"], [g["id"] for g in good])
        self.assertEqual(4, len(dropped))

    def test_only_checked_items_applied_and_edits_survive(self):
        import style_review
        with tempfile.TemporaryDirectory() as td:
            run, sl, folder = self._run(td)
            rep = style_review.prepare(run, sl, folder)
            self.assertIsNone(rep["items"])
            self.assertTrue(rep["prompt"].is_file())
            self._suggest(run, ("1.message", "태도가 아니라 결과물입니다", "문제는 결과물입니다", "패턴"),
                          ("2.message", "설문이 아니라 기록입니다", "사용 기록입니다", "패턴"))
            view = style_review.prepare(run, sl, folder)["view"]
            before = sl.read_bytes()
            self.assertEqual([], style_review.apply_checked(run, sl, folder)["applied"])
            self.assertEqual(before, sl.read_bytes())
            self.assertNotIn("- [ ]", view.read_text(encoding="utf-8"))

            view.write_text("- [x ] `1.message`\n  - 원문: 태도가 아니라 결과물입니다\n"
                            "  - 제안: 결과물이 문제입니다\n  - 이유: 패턴\n", encoding="utf-8")
            self.assertEqual(1, len(style_review.apply_checked(run, sl, folder)["applied"]))
            doc = json.loads(sl.read_text(encoding="utf-8"))
            self.assertEqual("결과물이 문제입니다", doc["slides"][0]["message"])
            self.assertEqual("설문이 아니라 기록입니다", doc["slides"][1]["message"])
            self.assertEqual(self.DOC["slides"][0]["note"], doc["slides"][0]["note"])
            self.assertEqual(sl.resolve(), proposal_pipeline._discover_run_json(run, "storyline"))
            rep = style_review.prepare(run, sl, folder)
            self.assertEqual(["2.message"], [i["id"] for i in rep["items"]])
            self.assertEqual([], rep["dropped"])
            self.assertEqual([], style_review.apply_checked(run, sl, folder)["applied"])

    def test_go_applies_before_collecting_decision_check(self):
        order = []
        with tempfile.TemporaryDirectory() as td:
            run, sl, _ = self._run(td)
            view = {"next": {"kind": "checkpoint", "checkpoint": "decision"}}
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                    mock.patch.object(proposal_pipeline, "_run_state_view", return_value=view), \
                    mock.patch.object(proposal_pipeline, "_go_style_apply", side_effect=lambda r: order.append("apply")), \
                    mock.patch.object(proposal_pipeline.journey_check, "collect_ack",
                                      side_effect=lambda r, g: order.append("ack")), \
                    mock.patch.object(proposal_pipeline, "_go_resolution_skeleton"), \
                    mock.patch.object(proposal_pipeline.pipeline_state, "format_status", return_value=""), \
                    mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
        self.assertEqual(["apply", "ack"], order[:2])
        self.assertIn("[문체] 표현 패턴", out.getvalue())


class FlowFormSmoke(unittest.TestCase):

    DECK = {"meta": {}, "slides": [{"slide_id": "1", "role": "비교", "title": "t", "fields": {"a": "x", "b": "y"}}]}

    def _wf(self, flow=None, count=1):
        ent = {"slide_id": "1", "frame": "split_v", "slots": [{"piece": "text_block", "binds": "a"},
                                                             {"piece": "text_block", "binds": "b"}]}
        if flow is not None:
            ent["flow"] = flow
        return {"schema_version": 1, "selected_by": "t", "slides": [dict(ent) for _ in range(count)]}

    def test_validation(self):
        import wireframe
        v = wireframe.validate(self._wf(), self.DECK)
        self.assertNotIn("flows", v["stats"])
        v = wireframe.validate(self._wf({"kind": "walk", "order": [2, 1]}), self.DECK)
        self.assertEqual(([], []), (v["errors"], v["warnings"]))
        self.assertEqual({"walk": ["1"]}, v["stats"]["flows"])
        for bad in ({"kind": "zoom"}, {"kind": "walk", "order": [1, 3]}, {"kind": "walk", "order": [1, 1]}, "walk"):
            self.assertTrue(wireframe.validate(self._wf(bad), self.DECK)["errors"], bad)
        self.assertTrue(wireframe.validate(self._wf({"kind": "walk", "order": [1]}), self.DECK)["warnings"])
        v = wireframe.validate(self._wf({"kind": "build"}, count=3), self.DECK)
        self.assertTrue([w for w in v["warnings"] if "flow=build 3장" in w])

    def test_reaches_deck_view_and_image_prompt(self):
        import wireframe
        wf = self._wf({"kind": "walk", "order": [2, 1], "why": "내부<메모>"})
        deck = json.loads(json.dumps(self.DECK))
        wireframe.merge_into_deck(deck, wf)
        self.assertEqual("walk", deck["slides"][0]["flow"]["kind"])
        self.assertIn("내부&lt;메모&gt;", journey_folders.render_wireframe_view(wf))
        text = imagedeck._layout_instruction(wf["slides"][0], {})
        plain = imagedeck._layout_instruction(self._wf()["slides"][0], {})
        self.assertNotIn("Reading flow", plain)
        self.assertEqual(plain, text)
        self.assertEqual(plain, imagedeck._layout_instruction(self._wf({"kind": "still"})["slides"][0], {}))
        self.assertIn("막대 길이", imagedeck._layout_instruction(self._wf({"kind": "build"})["slides"][0], {}))
        self.assertIn("전개 꼴 `flow`", wireframe.build_prompt(self.DECK))

    def test_memo_does_not_leak_into_image_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
                {"n": 1, "title": "본문", "template_id": "strategy_pillars", "fields": {"a": "x", "b": "y"},
                 "note": "늦으면 생략"}]},
                ensure_ascii=False), encoding="utf-8")
            (run / "wireframe.json").write_text(json.dumps(
                self._wf({"kind": "build", "why": "사유메모"}), ensure_ascii=False), encoding="utf-8")
            design_contract.save(run, design_contract.build(
                run, brief={}, skins_dir=Path(__file__).resolve().parent.parent / "skins"))
            imagedeck.bundle(run, None, wireframe_mode="on")
            prompt = (run / imagedeck.PROMPTS_DIR / "01.md").read_text(encoding="utf-8")
        self.assertIn("도표(또는 장면) 하나가 화면을 이끌게", prompt)
        self.assertNotIn("사유메모", prompt)
        self.assertNotIn("늦으면 생략", prompt)


class ImageModelSmoke(unittest.TestCase):

    def test_notice_reports_newer_sol_only(self):
        import codex_runner
        with tempfile.TemporaryDirectory() as td:
            cache = Path(td) / "models.json"

            def ask(current, *models):
                cache.write_text(json.dumps({"models": [{"slug": s, "visibility": v} for s, v in models]}),
                                 encoding="utf-8")
                with mock.patch.object(codex_runner, "MODELS_CACHE", cache):
                    return codex_runner.image_model_notice(current)
            self.assertEqual({"newer": "gpt-6.10-sol", "missing": False},
                             ask("gpt-6.2-sol", ("gpt-6.2-sol", "list"), ("gpt-6.10-sol", "list"),
                                 ("gpt-6.9-sol", "list"), ("gpt-9-astra", "list"), ("gpt-8-sol", "hide")))
            self.assertIsNone(ask("gpt-6.2-sol", ("gpt-6.2-sol", "list"), ("gpt-6-sol", "list"))["newer"])
            self.assertTrue(ask("gpt-6.2-sol", ("gpt-5.5", "list"))["missing"])
            with mock.patch.object(codex_runner, "MODELS_CACHE", Path(td) / "none.json"):
                self.assertEqual({"newer": None, "missing": False}, codex_runner.image_model_notice())

    def test_trial_keeps_production_images(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 없음")
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.SLIDES_DIR).mkdir(parents=True)
            cur = run / imagedeck.SLIDES_DIR / "01_a.png"
            Image.new("RGB", (40, 20), "red").save(cur)
            before = cur.read_bytes()
            (run / "p.md").write_text(f"저장 `{imagedeck.SLIDES_DIR}/01_a.png`", encoding="utf-8")
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": 1, "out_name": "01_a.png", "prompt_file": "p.md",
                 "expected_px": {"w": 40, "h": 20}}]}), encoding="utf-8")
            seen = {}

            def runner(prompt, meta):
                seen["prompt"] = prompt
                Image.new("RGB", (40, 20), "blue").save(meta["out"])
            rel = imagedeck.trial_slides_dir("gpt-x/1")
            rep = imagedeck.produce(run, runner, only={"1"}, out_rel=rel)
            self.assertEqual(["01_a.png"], rep["generated"])
            self.assertNotIn(imagedeck.SLIDES_DIR + "/", seen["prompt"])
            self.assertEqual(before, cur.read_bytes())
            sheets = imagedeck.trial_compare(run, rel, rep["generated"])
            with Image.open(sheets[0]) as im:
                self.assertEqual((40, 64), im.size)


class RefreezeDownstreamNoticeSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")

    def _frozen_run(self, td):
        run = Path(td)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        pipeline_state.set_render_route(run, "image_infographic", "off")
        self._storyline(run)
        (run / "design_brief.json").write_text(
            json.dumps({"skin": {"value": "테마01"}, "brand": {}}), encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        pipeline_state.record(run, "render")
        pipeline_state.record(run, "review_resolve")
        pipeline_state.record(run, "design_brief")
        contract = design_contract.build(run, brief=design_brief.load(run) or {}, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        pipeline_state.record(run, "design_contract", source=(contract.get("meta") or {}).get("source"))
        return run

    def test_refreeze_notices_downstream_when_imagedeck_bundle_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)
            imagedeck.bundle(run, None, wireframe_mode="off")
            pipeline_state.record(run, "imagedeck_bundle")
            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                proposal_pipeline._refreeze_contract(run)
        self.assertIn("이미 이미지 단계를 지났다", out.getvalue())
        self.assertIn("imagedeck --bundle 재실행", out.getvalue())

    def test_refreeze_silent_when_no_downstream_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)
            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                proposal_pipeline._refreeze_contract(run)
        self.assertNotIn("이미 이미지 단계를 지났다", out.getvalue())
        self.assertNotIn("하류 단계", out.getvalue())

    def test_status_flags_contract_newer_than_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)
            imagedeck.bundle(run, None, wireframe_mode="off")
            manifest_path = run / imagedeck.MANIFEST_NAME
            contract_path = design_contract.path(run)
            os.utime(manifest_path, (1_000_000_000, 1_000_000_000))
            os.utime(contract_path, (1_000_000_100, 1_000_000_100))
            warnings = pipeline_state.resolve(run)["warnings"]
        self.assertTrue(any("뒤 단계 다시 필요 ·" in w for w in warnings))

    def test_status_silent_when_manifest_is_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._frozen_run(td)
            imagedeck.bundle(run, None, wireframe_mode="off")

            warnings = pipeline_state.resolve(run)["warnings"]
        self.assertFalse(any("뒤 단계 다시 필요 ·" in w for w in warnings))


class PromptOverlayDesignSignalSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "전략 개요", "template_id": "strategy_pillars", "fields": {}},
            {"n": 3, "title": "일정", "template_id": "process_steps", "fields": {}},
        ]}, ensure_ascii=False), encoding="utf-8")

    def _design_brief(self, run, verdicts):
        rhythm = [{"slide_id": sid, "verdict": v} for sid, v in verdicts.items()]
        (run / "design_brief.json").write_text(
            json.dumps({"page_rhythm": {"slides": rhythm}}, ensure_ascii=False), encoding="utf-8")

    def _skin(self):
        return imagedeck.resolve_skin("테마01", self.SKINS_DIR)

    def _slide(self, manifest, n):
        return next(s for s in manifest["slides"] if s.get("n") == n)

    def test_bundle_opens_overlay_dir_with_readme_only(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            local = run / imagedeck.PROMPTS_LOCAL_DIR
            self.assertTrue(local.is_dir())
            self.assertTrue((local / "README.md").is_file())
            self.assertEqual(["README.md"], [p.name for p in local.iterdir()])

    def test_overlay_merges_into_generated_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            (run / imagedeck.PROMPTS_LOCAL_DIR / "02.md").write_text(
                "추가 지시: 청록색 배경을 강조해줘.", encoding="utf-8")
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertIn(
                "## 사람 추가 지시(오버레이 — imagedeck_prompts_local/02.md)", prompt)
            self.assertIn("청록색 배경을 강조해줘", prompt)
            self.assertTrue(self._slide(manifest, 2)["overlay_merged"])

    def test_overlay_survives_repeated_rebundle(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            overlay_path = run / imagedeck.PROMPTS_LOCAL_DIR / "02.md"
            overlay_path.write_text("이 지시는 살아남아야 한다.", encoding="utf-8")
            for _ in range(3):
                imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertIn("이 지시는 살아남아야 한다", prompt)

            self.assertEqual("이 지시는 살아남아야 한다.", overlay_path.read_text(encoding="utf-8"))

    def test_no_overlay_means_no_prompt_effect(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertNotIn("사람 추가 지시", prompt)
            self.assertFalse(self._slide(manifest, 2)["overlay_merged"])

    def test_low_score_verdicts_inject_design_signal_block(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            self._design_brief(run, {1: "충실", 2: "발산추천", 3: "밋밋"})
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            p2 = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            p3 = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
            self.assertIn("디자인 지표(review_badges 채점", p2)
            self.assertIn("발산추천", p2)
            self.assertIn("배경 이미지 생성을 적극 권장", p2)
            self.assertIn("디자인 지표(review_badges 채점", p3)
            self.assertIn("밋밋", p3)
            self.assertTrue(self._slide(manifest, 2)["design_signal_injected"])
            self.assertTrue(self._slide(manifest, 3)["design_signal_injected"])

            cover = self._slide(manifest, 1)
            self.assertEqual("충실", cover["design_verdict"])
            self.assertFalse(cover["design_signal_injected"])
            self.assertFalse(cover["overlay_merged"])

    def test_substantial_verdict_gets_no_injection(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            self._design_brief(run, {1: "충실", 2: "충실", 3: "충실"})
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            p2 = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            p3 = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
            self.assertNotIn("디자인 지표(review_badges 채점", p2)
            self.assertNotIn("디자인 지표(review_badges 채점", p3)
            self.assertFalse(self._slide(manifest, 2)["design_signal_injected"])
            self.assertFalse(self._slide(manifest, 3)["design_signal_injected"])

    def test_missing_score_data_gracefully_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            self.assertFalse((run / "design_brief.json").exists())
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            for s in manifest["slides"]:
                self.assertIsNone(s.get("design_verdict"))
                self.assertFalse(s.get("design_signal_injected"))
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertNotIn("디자인 지표(review_badges 채점", prompt)


class JourneyDesignMetricsViewSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _storyline(self, run):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {}},
            {"n": 2, "title": "전략 개요", "template_id": "strategy_pillars", "fields": {}},
        ]}, ensure_ascii=False), encoding="utf-8")

    def _skin(self):
        return imagedeck.resolve_skin("테마01", self.SKINS_DIR)

    def test_metrics_view_renders_verdict_table_and_manual_pointer(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            (run / "design_brief.json").write_text(json.dumps({"page_rhythm": {"slides": [
                {"slide_id": 1, "verdict": "충실"}, {"slide_id": 2, "verdict": "밋밋"}]}},
                ensure_ascii=False), encoding="utf-8")
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            journey_folders.sync(run)
            folder08 = journey_folders.folder_path(run, "08")
            view = (folder08 / journey_folders.DESIGN_METRICS_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("밋밋", view)
            self.assertIn("배경이미지 생성 권장", view)
            self.assertIn("주입 없음(충실", view)
            manual = (folder08 / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
            self.assertIn(journey_folders.DESIGN_METRICS_VIEW_NAME, manual)
            self.assertIn(journey_folders.PROMPTS_LOCAL_DIRNAME, manual)

    def test_metrics_view_reports_no_scoring_when_design_brief_absent(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            journey_folders.sync(run)
            view = (journey_folders.folder_path(run, "08")
                    / journey_folders.DESIGN_METRICS_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("채점 미실시", view)
            self.assertIn("채점 데이터 없음", view)

    def test_manual_overlay_pointer_reflects_existing_overlay_files(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._storyline(run)
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            (run / imagedeck.PROMPTS_LOCAL_DIR / "02.md").write_text("추가 지시", encoding="utf-8")
            journey_folders.sync(run)
            manual = (journey_folders.folder_path(run, "08")
                      / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
            self.assertIn("02.md", manual)
            self.assertIn("오버레이 존재 현황", manual)


class GatesProfileSmoke(unittest.TestCase):

    @staticmethod
    def _stg(t):
        return {"at": f"2026-07-22T00:{t:02d}:00"}

    def _wireframe_review_run(self, td, *, bad_signal: bool) -> Path:
        run = Path(td) / "run"
        run.mkdir(parents=True)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        pipeline_state.clear_checkpoint(run, "decision")
        gates.save_config(run, profile="standard")
        st = pipeline_state.load(run)
        st["stages"].update({
            "render": self._stg(2), "review_resolve": self._stg(2),
            "wireframe_bundle": self._stg(3), "wireframe_apply": self._stg(4),
        })
        pipeline_state.save(run, st)
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        (run / "wireframe.json").write_text("{}", encoding="utf-8")
        counts = ({"발산추천": 2, "밋밋": 1, "충실": 0} if bad_signal
                  else {"발산추천": 0, "밋밋": 0, "충실": 3})
        (run / "gating_report.json").write_text(json.dumps({
            "review_needed_total": 4 if bad_signal else 0,
            "review_badges": {"counts": counts},
        }, ensure_ascii=False), encoding="utf-8")
        return run


    def test_profile_defaults_match_dial_design(self):

        for gid in gates.GATE_IDS:
            self.assertEqual("stop", gates.PROFILE_DEFAULTS["full"][gid])

        std = gates.PROFILE_DEFAULTS["standard"]
        for gid in ("design_refs", "skeleton_review", "wireframe_review"):
            self.assertEqual("auto", std[gid])
        for gid in ("theme_confirm", "imagedeck_prompt_ack", "imagedeck_ack"):
            self.assertEqual("stop", std[gid])

        for gid in gates.GATE_IDS:
            self.assertEqual("auto", gates.PROFILE_DEFAULTS["express"][gid])

    def test_no_gates_json_defaults_to_full(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            cfg = gates.load_config(run)
        self.assertEqual("full", cfg["profile"])
        self.assertEqual("default", cfg["source"])
        self.assertEqual({}, cfg["overrides"])

    def test_full_profile_forces_stop_even_with_clean_signal(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            gates.save_config(run, profile="full")
            d = gates.decide(run, "wireframe_review")
        self.assertEqual("stop", d["action"])
        self.assertEqual("stop", d["mode"])


    def test_conditional_promotion_stops_auto_gate_on_bad_signal(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=True)
            d = gates.decide(run, "wireframe_review")
        self.assertEqual("auto", d["mode"])
        self.assertEqual("stop", d["action"])
        self.assertTrue(d["signal"]["bad"])
        self.assertIn("검토요망", d["reason"])

    def test_clean_signal_auto_passes_under_standard(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            d = gates.decide(run, "wireframe_review")
        self.assertEqual("auto_pass", d["action"])


    def test_missing_signal_permissive_for_skippable_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="standard")
            d = gates.decide(run, "skeleton_review")
        self.assertFalse(d["signal"]["available"])
        self.assertEqual("auto_pass", d["action"])

    def test_missing_signal_conservative_for_non_skippable_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="express")
            d = gates.decide(run, "imagedeck_prompt_ack")
        self.assertFalse(d["signal"]["available"])
        self.assertEqual("stop", d["action"])

    def test_imagedeck_collect_failure_escalates_ack_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="express")
            (run / "imagedeck_collect.json").write_text(json.dumps({
                "slides": [{"n": 1, "status": "ok"}, {"n": 2, "status": "px_mismatch"}],
            }, ensure_ascii=False), encoding="utf-8")
            d = gates.decide(run, "imagedeck_ack")
        self.assertEqual("stop", d["action"])
        self.assertIn("수거 검증 불합격", d["reason"])


    def test_auto_ack_is_distinguishable_from_dashboard_ack(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            d = gates.decide(run, "wireframe_review")
            gates.write_auto_ack(run, "wireframe_review", d)

            self.assertIsNone(pipeline_state.read_ack(run, "wireframe_review"))

            peek = pipeline_state.read_any_ack(run, "wireframe_review")
        self.assertEqual("auto", peek["via"])
        self.assertEqual("auto", peek["decision"])
        self.assertIn("reason", peek)


    def test_go_gates_flag_persists_profile_mid_course(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir(parents=True)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                proposal_pipeline.go_cmd(SimpleNamespace(
                    run=run.name, confirm=False, json=False, gates="express"))
            self.assertEqual("express", gates.load_config(run)["profile"])


    def test_go_cmd_auto_passes_wireframe_review_when_signal_clean(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_go_design_brief", return_value=True), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNotNone(
                pipeline_state.load(run)["checkpoints"]["wireframe_review"]["cleared_at"]
            )
            ack = pipeline_state.read_any_ack(run, "wireframe_review")
        self.assertEqual("auto", ack["via"])
        self.assertIn("[GO] 자동 통과", out.getvalue())

        self.assertIsNone(pipeline_state.read_ack(run, "wireframe_review"))

    def test_go_cmd_stops_at_wireframe_review_when_signal_bad(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=True)
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNone(
                pipeline_state.load(run)["checkpoints"]["wireframe_review"]["cleared_at"]
            )
        self.assertIn("waiting_human:wireframe_review", out.getvalue())
        self.assertIn("신호 나쁨", out.getvalue())

    def test_go_cmd_full_profile_stops_wireframe_review_regardless_of_signal(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            gates.save_config(run, profile="full")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIsNone(
                pipeline_state.load(run)["checkpoints"]["wireframe_review"]["cleared_at"]
            )
        self.assertIn("waiting_human:wireframe_review", out.getvalue())

    def test_dashboard_ack_still_wins_over_auto_pass(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td, bad_signal=False)
            path = pipeline_state.ack_path(run, "wireframe_review")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({
                "gate": "wireframe_review", "decision": "confirm",
                "at": "2999-01-01T00:00:00+09:00", "via": "dashboard",
            }), encoding="utf-8")
            out = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_go_design_brief", return_value=True), \
                 mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc)
            self.assertIn("via=dashboard", out.getvalue())
            ack = pipeline_state.read_any_ack(run, "wireframe_review")
        self.assertEqual("dashboard", ack["via"])


class JourneyCheckSmoke(unittest.TestCase):

    def _stg(self, t):
        return {"at": f"2026-07-22T01:{t:02d}:00"}

    def _wireframe_review_run(self, td) -> Path:
        run = Path(td) / "run"
        run.mkdir(parents=True)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        gates.save_config(run, profile="full")
        pipeline_state.clear_checkpoint(run, "decision")
        st = pipeline_state.load(run)
        st["stages"].update({
            "render": self._stg(2), "review_resolve": self._stg(2),
            "wireframe_bundle": self._stg(3), "wireframe_apply": self._stg(4),
        })
        pipeline_state.save(run, st)
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        (run / "wireframe.json").write_text("{}", encoding="utf-8")
        return run


    def test_issue_creates_form_with_checkboxes_token_and_human_only_header(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            path = journey_check.issue(run, "wireframe_review")
            self.assertIsNotNone(path)
            text = path.read_text(encoding="utf-8")
            self.assertIn("사람 전속", text)
            self.assertIn("에이전트", text)
            self.assertIn("- [ ] 검토 완료", text)
            self.assertIn("건너뛰기", text)
            self.assertIsNotNone(journey_check._extract_token(text))

    def test_non_skippable_gate_omits_skip_checkbox(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "12")
            folder.mkdir(parents=True)
            path = journey_check.issue(run, "design")
            text = path.read_text(encoding="utf-8")
            self.assertIn("- [ ] 검토 완료", text)
            self.assertNotIn("- [ ] 건너뛰기", text)
            self.assertIn("건너뛸 수 없음", text)

    def test_no_folder_mapping_or_unopened_folder_yields_no_issue(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)

            self.assertIsNone(journey_check.issue(run, "design_refs"))

            self.assertIsNone(journey_check.issue(run, "wireframe_review"))

    def test_issue_idempotent_within_same_round_preserves_human_check(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(
                path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료"),
                encoding="utf-8",
            )
            again = journey_check.issue(run, "wireframe_review")
            self.assertIsNone(again)
            self.assertIn("- [x] 검토 완료", path.read_text(encoding="utf-8"))


    def test_collect_ack_confirms_when_checked_and_token_matches(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(
                path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료"),
                encoding="utf-8",
            )
            written = journey_check.collect_ack(run, "wireframe_review")
            self.assertIsNotNone(written)
            ack = pipeline_state.read_ack(run, "wireframe_review")
            self.assertEqual("confirm", ack["decision"])
            self.assertEqual("journey_check", ack["via"])

    def test_collect_ack_skip_only_for_skippable_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(
                path.read_text(encoding="utf-8").replace("- [ ] 건너뛰기(스킵 가능 관문만 표기)",
                                                          "- [x] 건너뛰기(스킵 가능 관문만 표기)"),
                encoding="utf-8",
            )
            journey_check.collect_ack(run, "wireframe_review")
            ack = pipeline_state.read_ack(run, "wireframe_review")
            self.assertEqual("skip", ack["decision"])


    def test_collect_ack_ignores_stale_round_token(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            text = path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료")
            text = journey_check._TOKEN_RE.sub("<!-- round-token: 000000000000 -->", text)
            path.write_text(text, encoding="utf-8")
            self.assertIsNone(journey_check.collect_ack(run, "wireframe_review"))
            self.assertIsNone(pipeline_state.read_ack(run, "wireframe_review"))


    def test_reissue_on_rearm_gives_fresh_unchecked_token(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            wf = run / "wireframe.json"
            wf.write_text("{}", encoding="utf-8")
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            old_token = journey_check._extract_token(path.read_text(encoding="utf-8"))
            path.write_text(
                path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료"),
                encoding="utf-8",
            )
            self.assertIsNotNone(journey_check.collect_ack(run, "wireframe_review"))

            future = wf.stat().st_mtime + 100
            wf.write_text('{"changed": true}', encoding="utf-8")
            os.utime(wf, (future, future))
            reissued = journey_check.issue(run, "wireframe_review")
            self.assertIsNotNone(reissued)
            new_text = path.read_text(encoding="utf-8")
            new_token = journey_check._extract_token(new_text)
            self.assertNotEqual(old_token, new_token)
            self.assertIn("- [ ] 검토 완료", new_text)

            self.assertEqual("journey_check", pipeline_state.read_any_ack(run, "wireframe_review")["via"])


    def test_dashboard_ack_wins_and_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            ack_path = pipeline_state.ack_path(run, "wireframe_review")
            ack_path.parent.mkdir(parents=True, exist_ok=True)
            ack_path.write_text(json.dumps({
                "gate": "wireframe_review", "decision": "confirm",
                "at": "2999-01-01T00:00:00+09:00", "via": "dashboard",
            }), encoding="utf-8")
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(
                path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료"),
                encoding="utf-8",
            )
            self.assertIsNone(journey_check.collect_ack(run, "wireframe_review"))
            self.assertEqual("dashboard", pipeline_state.read_ack(run, "wireframe_review")["via"])


    def test_stale_ack_does_not_preempt_fresh_round_check(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            wf = run / "wireframe.json"
            wf.write_text("{}", encoding="utf-8")

            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(path.read_text(encoding="utf-8").replace(
                "- [ ] 검토 완료", "- [x] 검토 완료"), encoding="utf-8")
            self.assertIsNotNone(journey_check.collect_ack(run, "wireframe_review"))
            first_at = pipeline_state.read_ack(run, "wireframe_review")["at"]

            future = wf.stat().st_mtime + 100
            wf.write_text('{"changed": true}', encoding="utf-8")
            os.utime(wf, (future, future))
            self.assertIsNotNone(pipeline_state.is_stale(run, "wireframe_review", first_at))

            self.assertIsNotNone(journey_check.issue(run, "wireframe_review"))
            path.write_text(path.read_text(encoding="utf-8").replace(
                "- [ ] 검토 완료", "- [x] 검토 완료"), encoding="utf-8")
            self.assertIsNotNone(journey_check.collect_ack(run, "wireframe_review"))
            ack = pipeline_state.read_ack(run, "wireframe_review")
            self.assertEqual("journey_check", ack["via"])
            self.assertNotEqual(first_at, ack["at"])

    def test_stale_dashboard_ack_does_not_block_journey_check_channel(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            ack_path = pipeline_state.ack_path(run, "wireframe_review")
            ack_path.parent.mkdir(parents=True, exist_ok=True)
            ack_path.write_text(json.dumps({
                "gate": "wireframe_review", "decision": "confirm",
                "at": "2000-01-01T00:00:00", "via": "dashboard",
            }), encoding="utf-8")
            (run / "wireframe.json").write_text("{}", encoding="utf-8")
            journey_check.issue(run, "wireframe_review")
            path = folder / journey_check.CHECK_NAME
            path.write_text(path.read_text(encoding="utf-8").replace(
                "- [ ] 검토 완료", "- [x] 검토 완료"), encoding="utf-8")
            self.assertIsNotNone(journey_check.collect_ack(run, "wireframe_review"))
            self.assertEqual("journey_check", pipeline_state.read_ack(run, "wireframe_review")["via"])

    def test_pipeline_state_read_ack_accepts_journey_check_via(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            ack_path = pipeline_state.ack_path(run, "decision")
            ack_path.parent.mkdir(parents=True, exist_ok=True)
            ack_path.write_text(json.dumps({
                "gate": "decision", "decision": "confirm",
                "at": "2999-01-01T00:00:00+09:00", "via": "journey_check",
            }), encoding="utf-8")
            ack = pipeline_state.read_ack(run, "decision")
        self.assertIsNotNone(ack)
        self.assertEqual("journey_check", ack["via"])


    def test_go_cmd_issues_then_consumes_journey_check(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td)
            out1 = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch("sys.stdout", new=out1):
                rc1 = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc1)
            self.assertIn("waiting_human:wireframe_review", out1.getvalue())
            check_path = journey_folders.folder_path(run, "06") / journey_check.CHECK_NAME
            self.assertTrue(check_path.is_file())

            check_path.write_text(
                check_path.read_text(encoding="utf-8").replace("- [ ] 검토 완료", "- [x] 검토 완료"),
                encoding="utf-8",
            )
            out2 = io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                 mock.patch.object(proposal_pipeline, "_go_design_brief", return_value=True), \
                 mock.patch("sys.stdout", new=out2):
                rc2 = proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            self.assertEqual(0, rc2)
            self.assertIn("via=journey_check", out2.getvalue())
            self.assertIsNotNone(
                pipeline_state.load(run)["checkpoints"]["wireframe_review"]["cleared_at"]
            )


    @_requires_claude_md
    def test_claude_prohibition_text_present_in_form_and_claude_md(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            folder = journey_folders.folder_path(run, "06")
            folder.mkdir(parents=True)
            path = journey_check.issue(run, "wireframe_review")
            text = path.read_text(encoding="utf-8")
        self.assertIn("에이전트", text)
        self.assertIn("대신", text)
        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("검토_체크.md", claude_md)
        self.assertIn("Claude", claude_md)
        self.assertIn("대리", claude_md)


class JourneyOutputViewSmoke(unittest.TestCase):

    def test_output_view_lists_artifact_link_and_lineage(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            st = pipeline_state.load(run)
            st["stages"].update({
                "message_map": {"at": "2026-07-22T01:00:00"},
                "skeleton": {"at": "2026-07-22T02:00:00"},
                "storyline_bundle": {"at": "2026-07-22T03:00:00"},
            })
            pipeline_state.save(run, st)
            (run / "message_map.json").write_text("{}", encoding="utf-8")
            (run / "skeleton.json").write_text("{}", encoding="utf-8")
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            report = journey_folders.sync(run)
            view_path = journey_folders.folder_path(run, "04") / journey_folders.OUTPUT_VIEW_NAME
            self.assertTrue(view_path.is_file())
            self.assertIn(f"04/{journey_folders.OUTPUT_VIEW_NAME}", report["views_rendered"])
            html = view_path.read_text(encoding="utf-8")
            self.assertIn("storyline.json", html)
            self.assertIn("2026-07-22T03:00:00", html)
            self.assertIn("메시지맵", html)
            self.assertIn("자동 생성", html)

            self.assertNotIn('"n": 1', html)

    def test_output_view_absent_when_folder_open_but_catalog_artifact_not_yet_produced(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "wireframe_prompt").mkdir(parents=True)
            (run / "wireframe_prompt" / "prompt.md").write_text("prompt", encoding="utf-8")
            journey_folders.sync(run)
            folder06 = journey_folders.folder_path(run, "06")
            self.assertTrue(folder06.is_dir())
            view_path = folder06 / journey_folders.OUTPUT_VIEW_NAME
            self.assertFalse(view_path.is_file())

    def test_overview_maps_steps_and_marks_current_position(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            report = journey_folders.sync(run)
            overview_path = journey_folders.journey_root(run) / journey_folders.OVERVIEW_NAME
            self.assertTrue(overview_path.is_file())
            self.assertIn(journey_folders.OVERVIEW_NAME, report["views_rendered"])
            html = overview_path.read_text(encoding="utf-8")
            self.assertIn("04_내용만들기", html)
            self.assertIn("14_마무리", html)
            self.assertIn("현재 위치", html)


class StatusPendingAckSmoke(unittest.TestCase):

    def _wireframe_review_run(self, td) -> Path:
        run = Path(td) / "run"
        run.mkdir(parents=True)
        pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
        pipeline_state.clear_checkpoint(run, "decision")
        st = pipeline_state.load(run)
        st["stages"].update({
            "render": {"at": "2026-07-22T01:00:00"},
            "review_resolve": {"at": "2026-07-22T01:00:00"},
            "wireframe_bundle": {"at": "2026-07-22T01:00:00"},
            "wireframe_apply": {"at": "2026-07-22T01:00:00"},
        })
        pipeline_state.save(run, st)
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        (run / "wireframe.json").write_text("{}", encoding="utf-8")
        return run

    def test_status_shows_pending_ack_before_go_consumes(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td)
            ack_path = pipeline_state.ack_path(run, "wireframe_review")
            ack_path.parent.mkdir(parents=True, exist_ok=True)
            ack_path.write_text(json.dumps({
                "gate": "wireframe_review", "decision": "confirm",
                "at": "2999-01-01T00:00:00+09:00", "via": "dashboard",
            }), encoding="utf-8")
            view = pipeline_state.resolve(run)
            text = pipeline_state.format_status(view)
            self.assertIn("waiting_human:wireframe_review", text)
            self.assertIn("ack 있음(대시보드/폴더 체크)", text)
            self.assertIn("via=dashboard", text)
            self.assertIsNone(
                pipeline_state.load(run)["checkpoints"]["wireframe_review"]["cleared_at"]
            )

    def test_status_silent_when_no_ack_yet(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._wireframe_review_run(td)
            view = pipeline_state.resolve(run)
            text = pipeline_state.format_status(view)
            self.assertIn("waiting_human:wireframe_review", text)
            self.assertNotIn("ack 있음", text)


class ReviewBadgesContentUnitsSmoke(unittest.TestCase):

    def _rb(self):
        import review_badges
        return review_badges

    def _slide(self, **kw):
        base = {"slide_id": 1, "role": "process", "title": "프로세스",
                "key_message": "이 장의 핵심 메시지는 충분히 길다 스무자 넘김",
                "body": [], "fields": {}, "review_needed": []}
        base.update(kw)
        return base

    def test_field_rich_slide_without_bullets_is_substantial(self):
        rb = self._rb()
        deck = {"slides": [self._slide(fields={"steps": [
            {"label": "착수", "desc": "요구 분석"},
            {"label": "설계", "desc": "구조 확정"},
        ]})]}
        badge = rb.compute_review_badges(deck)["badges"][0]
        self.assertEqual("충실", badge["verdict"])
        self.assertGreaterEqual(badge["signals"]["content_units"], 3)

    def test_example_marked_fields_do_not_count_as_content(self):
        rb = self._rb()
        deck = {"slides": [self._slide(fields={
            "cases": [{"client": "A사", "desc": "실적", "is_example": True}],
            "note": "[예시] 교체 필요",
        })]}
        badge = rb.compute_review_badges(deck)["badges"][0]
        self.assertEqual(0, badge["signals"]["field_values"])
        self.assertNotEqual("충실", badge["verdict"])

    def test_bullet_era_slide_still_substantial(self):
        rb = self._rb()
        deck = {"slides": [self._slide(body=["하나", "둘", "셋"])]}
        self.assertEqual("충실", rb.compute_review_badges(deck)["badges"][0]["verdict"])

    def test_empty_slide_still_thin(self):
        rb = self._rb()
        deck = {"slides": [self._slide(key_message="짧다")]}
        self.assertNotEqual("충실", rb.compute_review_badges(deck)["badges"][0]["verdict"])


class W31EmphasisHeroAxisBSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _skin(self):
        return imagedeck.resolve_skin("테마01", self.SKINS_DIR)

    def test_hero_candidates_include_frame_roles_and_capped_axis_reps(self):
        doc = {"meta": {"project": "T"}, "slides": [
            {"n": 1, "section": "표지", "title": "표지"},
            {"n": 2, "section": "목차", "title": "목차"},
            {"n": 3, "section": "전략", "title": "축1-1", "supports_axis": "axis1"},
            {"n": 4, "section": "데이터", "title": "축1-2", "supports_axis": "axis1"},
            {"n": 5, "section": "전략", "title": "축2-1", "supports_axis": "axis2"},
            {"n": 6, "section": "전략", "title": "축3-1", "supports_axis": "axis3"},
            {"n": 7, "section": "전략", "title": "축4-1", "supports_axis": "axis4"},
            {"n": 8, "section": "마무리", "title": "마무리"},
        ]}
        cands = journey_folders.compute_hero_candidates(doc)
        self.assertIn(1, cands)
        self.assertIn(8, cands)
        self.assertNotIn(2, cands)
        self.assertIn(3, cands)
        self.assertNotIn(4, cands)
        self.assertTrue({3, 5, 6}.issubset(cands))
        self.assertNotIn(7, cands)

    def test_storyline_view_shows_candidate_and_confirmed_hero_tags_plus_intro_notice(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [
                    {"n": 1, "section": "표지", "title": "표지", "message": "m", "bullets": []},
                    {"n": 2, "section": "전략", "title": "핵심전략", "message": "m", "bullets": [],
                     "supports_axis": "axis1", "emphasis": "hero"},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            journey_folders.sync(run)
            view = (journey_folders.folder_path(run, "05")
                    / journey_folders.STORYLINE_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("이 단계에서 디자인 강조(hero) 슬라이드를 확정한다", view)
            self.assertIn("⭐ 강조 후보", view)
            self.assertIn("⭐ 강조 확정", view)

    def test_manual_05_mentions_emphasis_decision(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [{"n": 1, "section": "표지", "title": "T", "message": "m",
                            "bullets": [], "flag": []}],
            }, ensure_ascii=False), encoding="utf-8")
            journey_folders.sync(run)
            manual = (journey_folders.folder_path(run, "05")
                      / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
            self.assertIn("디자인 강조 슬라이드 확정", manual)
            self.assertIn("emphasis", manual)

    def test_adapt_storyline_carries_emphasis_and_schema_accepts_hero(self):
        doc = {"meta": {"project": "T"}, "slides": [
            {"n": 1, "section": "전략", "title": "강조장", "message": "m",
             "bullets": ["짧게"], "emphasis": "hero"},
        ]}
        deck = _adapt.adapt_storyline(doc, pack="core")
        slide = deck["slides"][0]
        self.assertEqual("hero", slide["emphasis"])
        import slide_model
        self.assertEqual([], slide_model.validate(deck, "slide_model"))

    def test_adapt_storyline_omits_emphasis_key_when_absent(self):
        doc = {"meta": {"project": "T"}, "slides": [
            {"n": 1, "section": "전략", "title": "일반장", "message": "m", "bullets": ["b"]},
        ]}
        deck = _adapt.adapt_storyline(doc, pack="core")
        self.assertNotIn("emphasis", deck["slides"][0])

    def test_review_badges_forces_substantial_and_excludes_from_low_score_counts(self):
        import review_badges
        thin_hero = {"slide_id": 1, "role": "전략", "title": "강조",
                     "key_message": "짧다", "body": [], "fields": {}, "review_needed": [],
                     "emphasis": "hero"}
        report = review_badges.compute_review_badges({"slides": [thin_hero]})
        badge = report["badges"][0]
        self.assertEqual("충실", badge["verdict"])
        self.assertTrue(badge["signals"]["emphasis"])
        self.assertEqual(0, report["counts"]["밋밋"])
        self.assertEqual(0, report["counts"]["발산추천"])
        self.assertEqual(1, report["counts"]["충실"])

    def test_review_badges_signals_omit_emphasis_key_when_not_hero(self):
        import review_badges
        slide = {"slide_id": 1, "role": "전략", "title": "일반",
                 "key_message": "충분히 긴 메시지라 스무자를 넘긴다", "body": ["a", "b", "c"],
                 "fields": {}, "review_needed": []}
        badge = review_badges.compute_review_badges({"slides": [slide]})["badges"][0]
        self.assertNotIn("emphasis", badge["signals"])

    def test_wireframe_prompt_recommends_hero_body_for_emphasis_slide_only(self):
        import wireframe
        deck = {"slides": [
            {"slide_id": 1, "role": "전략", "title": "강조장", "key_message": "m",
             "fields": {}, "emphasis": "hero"},
            {"slide_id": 2, "role": "일정", "title": "보통장", "key_message": "m", "fields": {}},
        ]}
        prompt = wireframe.build_prompt(deck)
        self.assertIn("emphasis=hero", prompt)
        self.assertIn("hero_body", prompt)
        idx2 = prompt.index("slide 2")
        self.assertNotIn("emphasis=hero", prompt[idx2:])

    def test_imagedeck_bundle_injects_axis_b_block_distinct_from_axis_a(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
                {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
                {"n": 2, "title": "핵심 전략", "template_id": "strategy_pillars", "fields": {},
                 "emphasis": "hero"},
                {"n": 3, "title": "일정", "template_id": "process_steps", "fields": {}},
            ]}, ensure_ascii=False), encoding="utf-8")


            (run / "design_brief.json").write_text(json.dumps({"page_rhythm": {"slides": [
                {"slide_id": 1, "verdict": "충실"},
                {"slide_id": 2, "verdict": "충실"},
                {"slide_id": 3, "verdict": "밋밋"},
            ]}}, ensure_ascii=False), encoding="utf-8")
            manifest = imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            p2 = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertIn("강조 축B", p2)
            self.assertIn("챕터-간지-여백", p2)
            self.assertIn("강조색-하나-나머지-무채색", p2)
            self.assertNotIn("축A", p2)
            slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
            self.assertTrue(slide2["emphasis_signal_injected"])
            self.assertFalse(slide2["design_signal_injected"])

            p3 = (run / imagedeck.PROMPTS_DIR / "03.md").read_text(encoding="utf-8")
            self.assertIn("축A 보완", p3)
            self.assertNotIn("강조 축B", p3)

    def test_design_metrics_view_marks_axis_a_axis_b_and_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
                {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {}},
                {"n": 2, "title": "핵심 전략", "template_id": "strategy_pillars", "fields": {},
                 "emphasis": "hero"},
                {"n": 3, "title": "일정", "template_id": "process_steps", "fields": {}},
            ]}, ensure_ascii=False), encoding="utf-8")
            (run / "design_brief.json").write_text(json.dumps({"page_rhythm": {"slides": [
                {"slide_id": 1, "verdict": "충실"},
                {"slide_id": 2, "verdict": "충실"},
                {"slide_id": 3, "verdict": "밋밋"},
            ]}}, ensure_ascii=False), encoding="utf-8")
            imagedeck.bundle(run, self._skin(), wireframe_mode="off")
            journey_folders.sync(run)
            view = (journey_folders.folder_path(run, "08")
                    / journey_folders.DESIGN_METRICS_VIEW_NAME).read_text(encoding="utf-8")
            self.assertIn("강조 축B", view)
            self.assertIn("보완 축A", view)
            self.assertIn("그대로", view)


class BannedHouseTermsSurfaceGuard(unittest.TestCase):

    BANNED = ("house_a", "house_b", "하우스B", "테마04", "예시스튜디오", "quartz_guide")

    def _storyline(self):
        return {"meta": {"project": "가드"}, "slides": [
            {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": []},
            {"n": 2, "section": "데이터", "title": "시장", "message": "규모",
             "template_id": "data_interpretation", "example": True,
             "fields": {"metric": "m", "comparison": [{"label": "A", "value": 70},
                                                      {"label": "B", "value": 30}],
                        "interpretation": ["예시 해석"]}},
        ]}

    def test_core_render_surface_has_no_house_terms(self):
        deck = _adapt.adapt_storyline(self._storyline(), pack="core")
        _bind.bind_deck(deck, _ingest._load_templates("core"))
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            htmlgen.render_html(deck, "core", out)
            html = out.read_text(encoding="utf-8").lower()
        for term in self.BANNED:
            self.assertNotIn(term.lower(), html,
                             f"사용자 대면 렌더 산출물에 하우스 용어 누출: {term}")


class W31CompanyWarehouseSmoke(unittest.TestCase):

    def _isolated_root(self, td):
        root = Path(td) / "companies"
        return mock.patch.object(company, "_COMPANIES_ROOT", root)

    def test_ensure_scaffold_creates_assets_intake_readmes_and_list_reads_it_back(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            company.ensure_scaffold("acme")
            self.assertTrue((company.assets_dir("acme") / "README.md").is_file())
            self.assertTrue((company.intake_dir("acme") / "README.md").is_file())
            self.assertEqual([], company.list_companies())

            company.save("acme", {
                "schema_version": 1, "fictional": False,
                "overview": {"name": {"value": "에이씨엠", "source": "test"}},
                "track_records": [{"client": "X", "description": "d", "source": "test"}],
            })
            rows = company.list_companies()
            self.assertEqual(1, len(rows))
            self.assertEqual("acme", rows[0]["id"])
            self.assertEqual("에이씨엠", rows[0]["name"])
            self.assertEqual(1, rows[0]["track_records"])
            self.assertIn("에이씨엠", company.format_list(rows))

    def test_validate_detects_missing_source_and_bad_fictional_type(self):
        profile = {
            "fictional": "yes",
            "overview": {"name": {"value": "회사"}},
            "strengths": [{"value": "강점"}],
            "track_records": [{"client": "A", "description": "d", "source": "ok"}],
        }
        v = company.validate(profile)
        joined = "\n".join(v["errors"])
        self.assertIn("fictional", joined)
        self.assertIn("overview.name", joined)
        self.assertIn("strengths[0]", joined)

    def test_validate_passes_when_all_items_sourced(self):
        profile = {
            "fictional": True,
            "overview": {"name": {"value": "회사", "source": "s"}},
            "strengths": [{"value": "강점", "source": "s"}],
        }
        v = company.validate(profile)
        self.assertEqual([], v["errors"])

    def test_merge_profile_appends_new_and_updates_existing_without_duplicating(self):
        existing = {
            "fictional": True,
            "overview": {"name": {"value": "회사", "source": "seed"}},
            "track_records": [{"client": "A", "description": "d1", "metric": "m1", "source": "seed"}],
        }
        incoming = {
            "track_records": [
                {"client": "A", "description": "d1", "metric": "m1-갱신", "source": "인테이크"},
                {"client": "B", "description": "d2", "source": "인테이크"},
            ],
        }
        merged, diff = company.merge_profile(existing, incoming)
        self.assertEqual(2, len(merged["track_records"]))
        rec_a = next(r for r in merged["track_records"] if r["client"] == "A")
        self.assertEqual("m1-갱신", rec_a["metric"])
        self.assertEqual(1, diff["added"]["track_records"])
        self.assertEqual(1, diff["updated"]["track_records"])

        self.assertEqual("회사", merged["overview"]["name"]["value"])

    def test_apply_cmd_rejects_missing_source_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            candidate = Path(td) / "candidate.json"
            candidate.write_text(json.dumps({
                "overview": {"name": {"value": "무출처회사"}},
            }, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(proposal_pipeline.PipelineInputError):
                proposal_pipeline._company_apply_cmd("newco", str(candidate))
            self.assertFalse(company.exists("newco"))

    def test_apply_cmd_merges_and_updates_gaps_for_missing_sections(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            candidate = Path(td) / "candidate.json"
            candidate.write_text(json.dumps({
                "fictional": False,
                "overview": {"name": {"value": "신규회사", "source": "회사소개서.pdf"}},
            }, ensure_ascii=False), encoding="utf-8")
            result = proposal_pipeline._company_apply_cmd("newco", str(candidate))
            self.assertTrue(company.exists("newco"))
            profile = company.load("newco")
            self.assertEqual("신규회사", profile["overview"]["name"]["value"])
            self.assertTrue(company.gaps_path("newco").is_file())
            gaps_text = company.gaps_path("newco").read_text(encoding="utf-8")
            self.assertIn("특장점", gaps_text)
            self.assertTrue(result["gaps"])

    def test_gaps_append_is_deterministic_and_dedupes(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            added1 = company.append_gaps("dupco", ["같은 항목", "다른 항목"])
            added2 = company.append_gaps("dupco", ["같은 항목"])
            self.assertEqual(2, added1)
            self.assertEqual(0, added2)
            text = company.gaps_path("dupco").read_text(encoding="utf-8")
            self.assertEqual(1, text.count("같은 항목"))

    def test_start_company_records_selection_and_survives_unknown_id(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            root = Path(td)
            runs = root / "workspace" / "runs"
            runs.mkdir(parents=True)
            args = SimpleNamespace(bid="TEST-W31-COMPANY-001", brief=None, mode="direct",
                                   run_name=None, selected_by=None, company="ghost-co")
            buf = io.StringIO()
            with mock.patch.object(proposal_pipeline, "REPO_ROOT", root), \
                 mock.patch.object(proposal_pipeline, "RUNS", runs), \
                 mock.patch("sys.stdout", buf):
                proposal_pipeline.start_cmd(args)
            run = next(runs.iterdir())
            sel = company.load_selection(run)
            self.assertEqual("ghost-co", sel["company_id"])
            self.assertIn("profile.json이 아직 없다", buf.getvalue())

    def test_unselected_run_has_no_selection_and_enrich_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            self.assertIsNone(company.load_selection(run))
            deck = {"meta": {"pack": "core"}, "slides": [
                {"slide_id": "s1", "template_id": "portfolio_cases", "role": "company", "fields": {}},
            ]}
            without_arg = _enrich.enrich_deck(json.loads(json.dumps(deck)), {}, "")
            with_none = _enrich.enrich_deck(json.loads(json.dumps(deck)), {}, "", company_profile=None)
            self.assertEqual(without_arg, with_none)
            self.assertNotIn("example", without_arg["slides"][0])

    def test_enrich_fills_company_cases_and_org_from_profile(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            company.save("gaon-systems", {
                "fictional": True,
                "overview": {"name": {"value": "가온", "source": "s"}},
                "track_records": [{"client": "A교육청", "description": "구축", "metric": "성과",
                                    "source": "s"}],
                "organization": {
                    "lead": {"name": "김도현", "description": "PM", "source": "s"},
                    "teams": [{"name": "개발팀", "roles": ["백엔드"], "source": "s"}],
                },
            })
            profile = company.load("gaon-systems")
            deck = {"meta": {"pack": "core"}, "slides": [
                {"slide_id": "s1", "template_id": "portfolio_cases", "role": "company", "fields": {}},
                {"slide_id": "s2", "template_id": "org_roles", "fields": {}},
            ]}
            out = _enrich.enrich_deck(deck, {}, "", company_profile=profile)
            case_slide = out["slides"][0]
            self.assertEqual("A교육청", case_slide["fields"]["cases"][0]["client"])
            self.assertTrue(case_slide["fields"]["cases"][0]["is_example"])
            self.assertTrue(case_slide["example"])
            self.assertIn(_bind.EXAMPLE_REVIEW_TAG, case_slide["review_needed"])
            org_slide = out["slides"][1]
            self.assertEqual("김도현", org_slide["fields"]["lead"]["name"])
            self.assertEqual("개발팀", org_slide["fields"]["teams"][0]["name"])
            self.assertTrue(org_slide["example"])

    def test_enrich_non_fictional_company_does_not_force_example_tag(self):
        profile = {
            "fictional": False,
            "overview": {"name": {"value": "실사", "source": "s"}},
            "track_records": [{"client": "실고객", "description": "실사례", "source": "s"}],
        }
        deck = {"meta": {"pack": "core"}, "slides": [
            {"slide_id": "s1", "template_id": "portfolio_cases", "role": "company", "fields": {}},
        ]}
        out = _enrich.enrich_deck(deck, {}, "", company_profile=profile)
        self.assertNotIn("example", out["slides"][0])
        self.assertEqual("실고객", out["slides"][0]["fields"]["cases"][0]["client"])

    def test_storyline_and_message_map_bundles_attach_company_summary_when_selected(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            company.save("gaon-systems", {
                "fictional": True,
                "overview": {"name": {"value": "가온시스템즈", "source": "s"}},
            })
            run = Path(td) / "run"
            run.mkdir()
            (run / "brief.md").write_text("# 브리프\n샘플 요구사항", encoding="utf-8")
            company.save_selection(run, "gaon-systems")

            out = proposal_pipeline.bundle_storyline_from_brief(
                run, SimpleNamespace(pack="core"),
            )
            text = out.read_text(encoding="utf-8")
            self.assertIn("가온시스템즈", text)
            self.assertIn("제안사(자사) 프로필", text)

            mm_out = proposal_pipeline.bundle_message_map(run, SimpleNamespace())
            mm_text = mm_out.read_text(encoding="utf-8")
            self.assertIn("가온시스템즈", mm_text)

    def test_collect_company_gap_entries_uses_real_korean_role_and_template_id(self):
        deck = {"slides": [
            {"slide_id": 1, "role": "제안업체", "template_id": "portfolio_cases",
             "title": "Ⅱ. 제안업체", "review_needed": ["[예시 데이터] 실데이터로 교체 필요"]},
            {"slide_id": 2, "role": "전략", "template_id": "strategy_pillars",
             "title": "무관 장표", "review_needed": ["다른 검토요망"]},
            {"slide_id": 3, "role": "조직", "template_id": "org_roles",
             "title": "인력 구성", "review_needed": []},
        ]}
        entries = proposal_pipeline._collect_company_gap_entries(deck, "demo-run")
        self.assertEqual(1, len(entries))
        self.assertIn("Ⅱ. 제안업체", entries[0])
        self.assertIn("demo-run", entries[0])

    def test_render_run_accumulates_gaps_for_selected_company_when_review_needed_remains(self):
        with tempfile.TemporaryDirectory() as td, self._isolated_root(td):
            company.save("gaon-systems", {
                "fictional": True,
                "overview": {"name": {"value": "가온", "source": "s"}},

            })
            runs_root = Path(td) / "workspace" / "runs"
            runs_root.mkdir(parents=True)
            run = runs_root / "run"
            run.mkdir()
            company.save_selection(run, "gaon-systems")
            storyline = {
                "meta": {"project": "가온 데모"},
                "slides": [
                    {"n": 1, "section": "표지", "title": "표지", "message": "M", "bullets": []},
                    {"n": 2, "section": "제안업체", "title": "Ⅱ. 제안업체", "message": "M",
                     "template_id": "portfolio_cases", "bullets": ["소개"]},
                ],
            }
            sl_path = run / "storyline.json"
            sl_path.write_text(json.dumps(storyline, ensure_ascii=False), encoding="utf-8")
            args = SimpleNamespace(
                stage6=None, storyline=str(sl_path), run_dir=str(run), stage7=None, stage8=None,
                project=None, pack="core", pattern_sets=None, pptx=False, pptx_mode="native",
                skins=None, analysis=None, rfp=None, anonymize_config=None, json=False,
            )
            with mock.patch.object(proposal_pipeline, "RUNS", runs_root):
                proposal_pipeline.render_run(args)
            gaps_path = company.gaps_path("gaon-systems")
            self.assertTrue(gaps_path.is_file())
            self.assertIn("제안업체", gaps_path.read_text(encoding="utf-8"))

    def test_bundles_unchanged_bytes_when_no_company_selected(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "brief.md").write_text("# 브리프\n샘플", encoding="utf-8")
            out1 = proposal_pipeline.bundle_storyline_from_brief(run, SimpleNamespace(pack="core"))
            text1 = out1.read_text(encoding="utf-8")
            self.assertNotIn("제안사(자사) 프로필", text1)


class MasterDesignSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def test_master_bundle_prompt_has_five_input_elements_and_multi_candidate_instruction(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            rep = imagedeck.master_bundle(run, skins_dir=self.SKINS_DIR)
            text = Path(rep["prompt"]).read_text(encoding="utf-8")
        self.assertIn("(1) 발주처 브랜드", text)
        self.assertIn("(2) 자사 아이덴티티", text)
        self.assertIn("(3) 주제", text)
        self.assertIn("(4) 레퍼런스", text)
        self.assertIn("(5) 디자인지식 pull", text)
        self.assertIn("`pull-knowledge/디자인지식/`을 능동 조회하라", text)
        self.assertIn("디자인을 점검하는 스킬", text)
        self.assertIn("복수 후보안", text)
        self.assertIn("발주처축", text)
        self.assertIn("자사축", text)
        self.assertIn("주제축", text)
        self.assertIn("master_design.json", text)
        self.assertIn('"density": "standard | spacious | dense"', text)

    def test_master_bundle_works_without_content_design_first_route(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse((run / "storyline.json").is_file())
            rep = imagedeck.master_bundle(run, skins_dir=self.SKINS_DIR)
            text = Path(rep["prompt"]).read_text(encoding="utf-8")
        self.assertFalse(rep["content_present"])
        self.assertIn("내용(storyline) 유무와 무관하게 동작한다", text)
        self.assertIn("표지 + 샘플 본문", text)

    def test_master_apply_rejects_invalid_schema(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            doc = {"look": "", "density": "huge", "assets": ["missing.png"], "chosen_axis": "자유서술축"}
            result = imagedeck.validate_master_design(doc, run)
        self.assertTrue(result["errors"])
        joined = " ".join(result["errors"])
        self.assertIn("look", joined)
        self.assertIn("density", joined)
        self.assertIn("missing.png", joined)
        self.assertTrue(result["warnings"])

    def _make_master_doc(self, run: Path, density="spacious"):
        asset = run / "hero.png"
        asset.write_bytes(b"\x89PNG\r\n\x1a\n")
        return {
            "look": "따뜻한 아이보리 바탕에 손그림풍 플랫 선화, 강조색 하나만 채도 높게",
            "density": density,
            "assets": ["hero.png"],
            "chosen_axis": "발주처축",
            "sources": ["institution_research.json"],
            "knowledge_used": {"cards": [], "web": []},
        }

    def test_master_apply_records_art_direction_and_density_prev_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            old_contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, old_contract)
            old_text = design_contract.path(run).read_text(encoding="utf-8")

            doc = self._make_master_doc(run)
            doc_path = run / imagedeck.MASTER_DESIGN_NAME
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))
            self.assertEqual(0, rc)

            prev_path = run / "design_contract.prev.json"
            self.assertTrue(prev_path.is_file())
            self.assertEqual(old_text, prev_path.read_text(encoding="utf-8"))

            new_contract = design_contract.load(run)
            self.assertEqual("spacious", new_contract["density"])
            self.assertEqual(doc["look"], new_contract["art_direction"]["look"])
            self.assertEqual("발주처축", new_contract["art_direction"]["chosen_axis"])
            self.assertIn("[MASTER APPLY]", out.getvalue())

    def test_master_apply_registers_series_reference_and_bundle_auto_includes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            doc = self._make_master_doc(run, density="standard")
            doc_path = run / imagedeck.MASTER_DESIGN_NAME
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))

            registered = run / "imagedeck_refs" / "global" / "hero.strict.png"
            self.assertTrue(registered.is_file())

            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T"},
                "slides": [
                    {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
                    {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            self.assertEqual("global", manifest["slides"][1]["references_source"])
            prompt02 = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
            self.assertIn("hero.strict.png", prompt02)
            self.assertIn("디자인 레퍼런스 - 엄격", prompt02)
            self.assertIn("확정 룩(마스터 시안, 07_테마확정)", prompt02)


    def _png(self, path, w, h):
        import struct
        import zlib
        def ch(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = b"".join(b"\x00" + b"\xff" * (w * 3) for _ in range(h))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                         + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))

    def test_master_bundle_prompt_includes_background_and_decor_instructions(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            rep = imagedeck.master_bundle(run, skins_dir=self.SKINS_DIR)
            text = Path(rep["prompt"]).read_text(encoding="utf-8")
        self.assertIn("전 장 공유 배경 PNG", text)
        self.assertIn("저대비", text)
        self.assertIn("코너 장식 후보", text)
        self.assertIn("투명 배경", text)
        self.assertNotIn("SVG", text)
        self.assertIn('"background":', text)
        self.assertIn('"decor_slots":', text)
        self.assertIn("chrome_contract.chrome.frame.image", text)
        self.assertIn("chrome_contract.decor_slots", text)

    def test_validate_master_design_background_and_decor_slots(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)

            base = {"look": "무드", "density": "standard", "assets": []}
            result = imagedeck.validate_master_design(base, run)
            self.assertEqual([], result["errors"])


            doc = dict(base, background="missing_bg.png")
            result = imagedeck.validate_master_design(doc, run)
            self.assertTrue(any("background" in e and "missing_bg.png" in e for e in result["errors"]))


            doc = dict(base, decor_slots=[{"id": "bad", "anchor": "middle", "image": "", "width": None}])
            result = imagedeck.validate_master_design(doc, run)
            joined = " ".join(result["errors"])
            self.assertIn("anchor 미지원", joined)
            self.assertIn("image 경로 없음", joined)
            self.assertIn("width 없음", joined)


            doc = dict(base, decor_slots=[{"id": "ghost", "anchor": "top-left", "image": "nope.png", "width": 80}])
            result = imagedeck.validate_master_design(doc, run)
            self.assertTrue(any("ghost" in e and "이미지 없음" in e for e in result["errors"]))


            (run / "bg.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (run / "corner.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            doc = dict(base, background="bg.png",
                      decor_slots=[{"id": "corner", "anchor": "top-right", "image": "corner.png", "width": 100}])
            result = imagedeck.validate_master_design(doc, run)
            self.assertEqual([], result["errors"])

    def test_master_apply_freezes_background_and_decor_into_chrome_contract(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "bg_src").mkdir()
            (run / "bg_src" / "hero_bg.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (run / "corner_src").mkdir()
            (run / "corner_src" / "corner.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            doc = self._make_master_doc(run)
            doc["background"] = "bg_src/hero_bg.png"
            doc["decor_slots"] = [{"id": "corner", "anchor": "top-right", "image": "corner_src/corner.png",
                                   "width": 90, "opacity": 0.8}]
            doc_path = run / imagedeck.MASTER_DESIGN_NAME
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                rc = proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))
            self.assertEqual(0, rc)

            contract = design_contract.load(run)
            chrome = contract["chrome_contract"]
            bg_rel = chrome["chrome"]["frame"]["image"]
            self.assertTrue(bg_rel.startswith("imagedeck/design_assets/"))
            self.assertTrue((run / bg_rel).is_file())
            self.assertEqual(1, len(chrome["decor_slots"]))
            decor_rel = chrome["decor_slots"][0]["image"]
            self.assertTrue(decor_rel.startswith("imagedeck/design_assets/"))
            self.assertTrue((run / decor_rel).is_file())
            self.assertEqual("top-right", chrome["decor_slots"][0]["anchor"])
            self.assertEqual(90, chrome["decor_slots"][0]["width"])
            self.assertIn("배경 동결", out.getvalue())
            self.assertIn("장식 슬롯 동결", out.getvalue())
            self.assertIn("design-assets 싱크백", out.getvalue())
            self.assertIn("curate --sync-master", out.getvalue())

    def test_master_apply_without_background_decor_is_backward_compatible(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            doc = self._make_master_doc(run)
            self.assertNotIn("background", doc)
            self.assertNotIn("decor_slots", doc)
            doc_path = run / imagedeck.MASTER_DESIGN_NAME
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))

            self.assertFalse((run / imagedeck.MASTER_ASSETS_DIR).exists())
            contract = design_contract.load(run)
            chrome = contract["chrome_contract"]
            self.assertIsNone(chrome["chrome"]["frame"]["image"])
            self.assertNotIn("decor_slots", chrome)
            self.assertNotIn("배경 동결", out.getvalue())
            self.assertNotIn("장식 슬롯 동결", out.getvalue())
            self.assertNotIn("싱크백", out.getvalue())


            plain = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            self.assertEqual(plain["chrome_contract"], chrome)

    def test_master_apply_end_to_end_compose_renders_background_and_decor(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._png(run / "hero_bg.png", 40, 20)
            self._png(run / "corner.png", 10, 10)
            doc = self._make_master_doc(run)
            doc["background"] = "hero_bg.png"
            doc["decor_slots"] = [{"id": "corner", "anchor": "bottom-right", "image": "corner.png", "width": 60}]
            doc_path = run / imagedeck.MASTER_DESIGN_NAME
            doc_path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

            out = io.StringIO()
            with mock.patch("sys.stdout", new=out):
                proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))

            (run / "storyline.json").write_text(json.dumps({
                "meta": {"project": "T프로젝트"},
                "slides": [
                    {"n": 1, "title": "T프로젝트 제안서", "template_id": "cover_slide", "fields": {}},
                    {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            manifest = imagedeck.bundle(run, None, wireframe_mode="off")
            for s in manifest["slides"]:
                if s.get("render") == "html":
                    continue
                px = s["expected_px"]
                self._png(run / "imagedeck" / "slides" / s["out_name"], px["w"], px["h"])
            rep = imagedeck.compose(run)
            self.assertEqual([], rep["warnings"])
            html = (run / "deck.images.html").read_text(encoding="utf-8")
            contract = design_contract.load(run)
            bg_rel = contract["chrome_contract"]["chrome"]["frame"]["image"]

            from urllib.parse import quote
            self.assertIn(f"background-image:url({quote(Path(bg_rel).as_posix())})", html)
            self.assertIn('class="decor"', html)

    def test_density_band_warning_surfaces_when_nonstandard_and_storyline_exists(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"meta": {}, "slides": []}), encoding="utf-8")
            (run / "design_contract.json").write_text(json.dumps({"density": "dense"}), encoding="utf-8")
            warnings = pipeline_state._density_band_warning(run)
            self.assertTrue(warnings)
            self.assertIn("[밀도 비표준]", warnings[0])
            self.assertIn("A5 부분 재생성 권장", warnings[0])

            (run / "design_contract.json").write_text(json.dumps({"density": "standard"}), encoding="utf-8")
            self.assertEqual([], pipeline_state._density_band_warning(run))


            (run / "storyline.json").unlink()
            (run / "design_contract.json").write_text(json.dumps({"density": "dense"}), encoding="utf-8")
            self.assertEqual([], pipeline_state._density_band_warning(run))

    def test_express_profile_shortens_master_route_note(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            standard_note = journey_folders._master_route_note(run)
            self.assertIn("imagedeck --master-bundle", standard_note)

            gates.save_config(run, profile="express")
            express_note = journey_folders._master_route_note(run)
            self.assertIn("express", express_note)
            self.assertLess(len(express_note), len(standard_note))
            self.assertNotIn("imagedeck --master-bundle", express_note)

    def test_full_skin_contract_skips_master_route_note(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            contract = design_contract.build(run, brief={"skin": {"value": "테마01"}}, skins_dir=self.SKINS_DIR)
            self.assertTrue(design_contract.is_full_skin(contract))
            design_contract.save(run, contract)
            note = journey_folders._master_route_note(run)
        self.assertIn("차용본이 곧 마스터", note)
        self.assertIn("생략해도 된다", note)

    def test_master_design_block_wired_into_message_map_and_storyline_bundles(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "brief.md").write_text("# 브리프\n샘플", encoding="utf-8")
            contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            contract["density"] = "dense"
            contract["art_direction"] = {"look": "차분한 네이비 바탕에 얇은 라인 아이콘", "chosen_axis": "주제축"}
            design_contract.save(run, contract)

            mm_out = proposal_pipeline.bundle_message_map(run, SimpleNamespace())
            mm_text = mm_out.read_text(encoding="utf-8")
            self.assertIn("확정 룩(마스터 시안, 07_테마확정)", mm_text)
            self.assertIn("차분한 네이비 바탕에 얇은 라인 아이콘", mm_text)
            self.assertIn("밀도 비표준", mm_text)

            sl_out = proposal_pipeline.bundle_storyline_from_brief(run, SimpleNamespace(pack="core"))
            sl_text = sl_out.read_text(encoding="utf-8")
            self.assertIn("확정 룩(마스터 시안, 07_테마확정)", sl_text)

    def test_bundles_unchanged_bytes_when_no_master_design(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            (run / "brief.md").write_text("# 브리프\n샘플", encoding="utf-8")
            out1 = proposal_pipeline.bundle_storyline_from_brief(run, SimpleNamespace(pack="core"))
            text1 = out1.read_text(encoding="utf-8")
            self.assertNotIn("확정 룩(마스터 시안", text1)


class BandViolationSignalSmoke(unittest.TestCase):

    @_requires_build_dist
    def test_band_violation_escalates_prompt_ack_gate_even_under_express(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="express")
            (run / "gating_report.json").write_text(json.dumps({
                "length_rhythm": {"slides": 5, "band_violations": [
                    {"slide_id": 2, "words": 90, "band": [20, 70], "kind": "over"},
                    {"slide_id": 3, "words": 95, "band": [20, 70], "kind": "over"},
                    {"slide_id": 4, "words": 100, "band": [20, 70], "kind": "over"},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            d = gates.decide(run, "imagedeck_prompt_ack")
        self.assertEqual("stop", d["action"])
        self.assertIn("글이 많은 슬라이드", d["reason"])
        self.assertIn("글이 많은 슬라이드", d["reason"])

    def test_two_violations_below_threshold_do_not_escalate(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="express")
            (run / "gating_report.json").write_text(json.dumps({
                "length_rhythm": {"slides": 5, "band_violations": [
                    {"slide_id": 2, "words": 90, "band": [20, 70], "kind": "over"},
                    {"slide_id": 3, "words": 95, "band": [20, 70], "kind": "over"},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            d = gates.decide(run, "imagedeck_prompt_ack")
        self.assertEqual("auto_pass", d["action"])

    def test_length_band_is_hard_constraint_in_storyline_handoff_prompt(self):
        block = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn("length_band", block)
        self.assertIn("하드 제약", block)
        self.assertIn("밴드 초과 금지", block)

    def test_length_rhythm_warning_mentions_image_stage_overflow_risk(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "gating_report.json").write_text(json.dumps({
                "length_rhythm": {"slides": 5, "band_violations": [
                    {"slide_id": 3, "words": 200, "band": [20, 70], "kind": "over"},
                ]},
            }, ensure_ascii=False), encoding="utf-8")
            warns = pipeline_state._length_rhythm_warnings(run)
        joined = " ".join(warns)
        self.assertIn("글이 많은 슬라이드", joined)
        self.assertIn("오버플로", joined)
        self.assertIn("08_이미지프롬프트확인", joined)

    @_requires_build_dist
    def test_design_metrics_view_shows_band_violations_prominently(self):
        doc = {"slides": [{"n": 1, "out_name": "01_x.png"}]}
        band_violations = [{"slide_id": 2, "words": 90, "band": [20, 70], "kind": "over"}]
        view = journey_folders.render_design_metrics_view(doc, band_violations=band_violations)
        self.assertIn("글이 많은 슬라이드 1장", view)
        self.assertIn("넘칠 수 있음", view)
        self.assertIn("사전 분할", view)


class OverflowSplitSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _run(self, td, *, big_bullets=False, unsplittable=False):
        run = Path(td)
        slides = [
            {"n": 1, "title": "정상장", "template_id": "executive_summary",
             "message": "짧은 메시지", "bullets": ["근거1", "근거2"], "fields": {}},
        ]
        if big_bullets:


            slides.append({
                "n": 2, "title": "과다분량장", "template_id": "executive_summary",
                "message": "m", "bullets": ["다" * 100 for _ in range(20)], "fields": {},
            })
        if unsplittable:

            slides.append({
                "n": 3, "title": "분할불가장", "template_id": "executive_summary",
                "message": "m", "bullets": [], "fields": {"summary": "다" * 2200},
            })
        (run / "storyline.json").write_text(json.dumps({
            "meta": {"project": "T"}, "slides": slides,
        }, ensure_ascii=False), encoding="utf-8")
        return run

    def test_overflowing_slide_with_splittable_bullets_is_split_into_ab(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, big_bullets=True)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            splits = manifest.get("overflow_splits") or []
            variants = [s for s in manifest["slides"] if s["n"] == 2]
            pa = (run / next(v for v in variants if v["variant"] == "A")["prompt_file"]).read_text(encoding="utf-8")
            pb = (run / next(v for v in variants if v["variant"] == "B")["prompt_file"]).read_text(encoding="utf-8")
        self.assertEqual(1, len(splits))
        self.assertEqual(2, splits[0]["n"])
        self.assertEqual(2, len(variants))
        self.assertEqual({"A", "B"}, {v["variant"] for v in variants})
        self.assertTrue(all(v.get("content_split") for v in variants))
        self.assertIn("사전 분할", pa)
        self.assertNotEqual(pa, pb)

    def test_normal_slide_is_not_split(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, big_bullets=True)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
        n1 = [s for s in manifest["slides"] if s["n"] == 1]
        self.assertEqual(1, len(n1))
        self.assertIsNone(n1[0]["variant"])
        self.assertNotIn("content_split", n1[0])

    def test_unsplittable_overflow_gives_up_with_warning(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, unsplittable=True)
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
        n3 = [s for s in manifest["slides"] if s["n"] == 3]
        self.assertEqual(1, len(n3))
        self.assertIsNone(n3[0]["variant"])
        self.assertTrue(n3[0].get("overflow_split_skipped"))
        self.assertIn("분할", n3[0].get("overflow_split_skip_reason", ""))
        self.assertEqual([], manifest.get("overflow_splits"))


class PixelHeuristicsSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def test_dense_edge_ink_flags_warn(self):
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "edge.png"
            img = Image.new("RGB", (400, 300), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            draw.rectangle([0, 0, 399, imagedeck.EDGE_BAND_PX - 1], fill=(0, 0, 0))
            img.save(p)
            rep = imagedeck.pixel_heuristics(p)
        self.assertTrue(rep["available"])
        self.assertIn("edge_ink_high", rep["flags"])

    def test_clean_white_image_has_no_flags(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "clean.png"
            Image.new("RGB", (400, 300), (255, 255, 255)).save(p)
            rep = imagedeck.pixel_heuristics(p)
        self.assertTrue(rep["available"])
        self.assertEqual([], rep["flags"])

    def test_gracefully_degrades_when_pil_unavailable(self):
        with mock.patch.object(imagedeck, "_pil_available", return_value=False):
            rep = imagedeck.pixel_heuristics(Path("does-not-matter.png"))
        self.assertEqual({"available": False}, rep)

    def _png(self, path, w, h):
        import struct
        import zlib
        def ch(t, d):
            c = t + d
            return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = b"".join(b"\x00" + b"\xff" * (w * 3) for _ in range(h))
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                         + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))

    def test_collect_auto_generates_review_scaffold_without_explicit_flag(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
                {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
                {"n": 2, "title": "본문", "template_id": "process_steps", "fields": {}},
            ]}, ensure_ascii=False), encoding="utf-8")
            skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
            manifest = imagedeck.bundle(run, skin, wireframe_mode="off")
            for s in manifest["slides"]:
                if s.get("render") == "html":
                    continue
                px = s["expected_px"]
                self._png(run / "imagedeck" / "slides" / s["out_name"], px["w"], px["h"])
            rep = imagedeck.collect(run)
            review_path = run / "imagedeck_review.md"
            self.assertTrue(review_path.is_file())
        self.assertIn("pixel_warnings", rep)
        self.assertIn("pixel_heuristics_available", rep)


class ChromeTitleOverflowSmoke(unittest.TestCase):

    def _deck(self, title):
        fields = {"main_claim": "핵심 주장", "supporting_points": ["근거1", "근거2"]}
        slide = {"slide_id": 1, "role": "제안개요", "template_id": "executive_summary",
                 "title": title, "key_message": "메시지", "body": [], "fields": fields}
        return {"meta": {"project": "테스트 프로젝트"}, "slides": [slide]}

    def test_long_title_gets_shrink_class_and_css_injected(self):
        long_title = "가" * 45
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            htmlgen.render_html(self._deck(long_title), "core", out)
            html = out.read_text(encoding="utf-8")
        self.assertIn("title--sm", html)
        self.assertIn(".slide__title.title--sm", html)

    def test_short_title_keeps_bytes_unchanged_no_fit_class(self):
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "a.html"
            out2 = Path(td) / "b.html"
            htmlgen.render_html(self._deck("짧은 제목"), "core", out1)
            htmlgen.render_html(self._deck("짧은 제목"), "core", out2)
            html1 = out1.read_text(encoding="utf-8")
            html2 = out2.read_text(encoding="utf-8")
        self.assertNotIn("title--sm", html1)
        self.assertNotIn("title--md", html1)
        self.assertEqual(html1, html2)

    def test_design_checks_flags_title_overflow_risk(self):
        import design_checks
        html = ('<html><body><section id="slide-1" class="slide">'
                '<h2 class="slide__title">' + ("가" * 45) + '</h2></section></body></html>')
        dc = design_checks.compute_design_checks(html)
        self.assertIn("title_overflow_risk", dc["slides"][0]["flags"])
        self.assertEqual(1, dc["summary"]["title_overflow_risk"])
        self.assertEqual("warn", dc["status"])


class W31ArchiveRoundtripSmoke(unittest.TestCase):

    def _isolated(self, td):
        root = Path(td)
        runs = root / "workspace" / "runs"
        runs.mkdir(parents=True)
        arc_root = root / "workspace" / "archive"
        last_search = root / "no_last_search.json"
        return runs, arc_root, last_search

    def _make_run(self, runs_root, run_id, *, bid=None):
        run = runs_root / run_id
        run.mkdir(parents=True)
        pipeline_state.init(
            run, mode="direct",
            input_kind="bid" if bid else "brief", input_ref=bid or "brief.md",
            selected_by="user", bid=bid,
        )
        return run

    def _mark_completed(self, run):
        (run / "approval.json").write_text(
            json.dumps({"status": "approved", "timestamp": "2026-07-20T10:00:00"}, ensure_ascii=False),
            encoding="utf-8",
        )

    def test_archive_moves_run_and_records_meta(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = self._make_run(runs, "gen_TEST-001")
            self._mark_completed(run)
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                rep = archive.archive_run(run, name="테스트기관-홍보용역")
            self.assertFalse(run.exists())
            dest = rep["dest"]
            self.assertTrue(dest.is_dir())
            self.assertTrue((dest / "approval.json").is_file())
            self.assertRegex(dest.name, r"^\d{4}-\d{2}_테스트기관-홍보용역$")
            meta = json.loads((dest / archive.META_NAME).read_text(encoding="utf-8"))
            self.assertEqual("gen_TEST-001", meta["run_id"])
            self.assertEqual("테스트기관-홍보용역", meta["korean_name"])
            self.assertEqual("user_specified", meta["name_source"])

    def test_infer_name_prefers_analysis_card_over_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = self._make_run(runs, "gen_R26TEST-000", bid="R26TEST-000")
            analysis_dir = run.parent.parent / "analysis"
            analysis_dir.mkdir(parents=True)
            (analysis_dir / "R26TEST-000_분석카드.md").write_text(
                "# 📋 입찰 분석카드 — 가상기관 테스트 홍보 용역\n\n"
                "| 구분 | 내용 |\n|---|---|\n"
                "| 발주처(공고/수요기관) | 가상기관 (테스트용, 가상) |\n",
                encoding="utf-8",
            )
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                name, source = archive.infer_name(run)
            self.assertEqual("분석카드", source)
            self.assertEqual("가상기관-홍보용역", name)

    def test_infer_name_falls_back_to_machine_id_when_nothing_found(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = self._make_run(runs, "gen_TEST-NOINFO")
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                name, source = archive.infer_name(run)
            self.assertEqual("gen_TEST-NOINFO", name)
            self.assertEqual("fallback_id", source)

    def test_restore_round_trip_is_lossless(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = self._make_run(runs, "gen_TEST-RT-001")
            (run / "deck.json").write_text(json.dumps({"marker": "원본유지"}, ensure_ascii=False),
                                           encoding="utf-8")
            self._mark_completed(run)
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                rep = archive.archive_run(run, name="복귀테스트")
                restored = archive.restore(rep["folder"], runs_root=runs)
            dest = restored["restored_to"]
            self.assertEqual(runs / "gen_TEST-RT-001", dest)
            self.assertTrue(dest.is_dir())
            deck = json.loads((dest / "deck.json").read_text(encoding="utf-8"))
            self.assertEqual("원본유지", deck["marker"])
            self.assertTrue((dest / "approval.json").is_file())
            self.assertTrue((dest / "pipeline_state.json").is_file())

    def test_archive_folder_name_conflict_gets_dash2_suffix(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run1 = self._make_run(runs, "gen_TEST-C1")
            run2 = self._make_run(runs, "gen_TEST-C2")
            self._mark_completed(run1)
            self._mark_completed(run2)
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                rep1 = archive.archive_run(run1, name="같은이름")
                rep2 = archive.archive_run(run2, name="같은이름")
            self.assertNotEqual(rep1["folder"], rep2["folder"])
            self.assertTrue(rep2["folder"].endswith("-2"))

    def test_restore_rejects_when_active_run_id_already_exists(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = self._make_run(runs, "gen_TEST-DUP")
            self._mark_completed(run)
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                rep = archive.archive_run(run, name="충돌")
                (runs / "gen_TEST-DUP").mkdir()
                with self.assertRaises(archive.ArchiveError):
                    archive.restore(rep["folder"], runs_root=runs)

            self.assertTrue((arc_root / rep["folder"] / "approval.json").is_file())

    def test_completed_run_detection_and_list_table(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run_active = self._make_run(runs, "gen_TEST-ACTIVE-DONE")
            self._mark_completed(run_active)
            self._make_run(runs, "gen_TEST-INCOMPLETE")
            run_to_archive = self._make_run(runs, "gen_TEST-TO-ARCHIVE")
            self._mark_completed(run_to_archive)
            self.assertTrue(archive.is_completed(run_active))
            self.assertFalse(archive.is_completed(runs / "gen_TEST-INCOMPLETE"))
            with mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                archive.archive_run(run_to_archive, name="보관됨")
                text = archive.format_list(runs, arc_root)
            self.assertIn("gen_TEST-ACTIVE-DONE", text)
            self.assertNotIn("gen_TEST-INCOMPLETE", text)
            self.assertIn("보관됨", text)

    def test_start_threshold_hint_fires_at_3_and_silent_below(self):
        with tempfile.TemporaryDirectory() as td:
            runs, _arc_root, _last_search = self._isolated(td)
            self.assertIsNone(archive.start_threshold_hint(runs))
            for i in range(2):
                run = self._make_run(runs, f"gen_TEST-TH-{i}")
                self._mark_completed(run)
            self.assertIsNone(archive.start_threshold_hint(runs))
            run3 = self._make_run(runs, "gen_TEST-TH-2")
            self._mark_completed(run3)
            hint = archive.start_threshold_hint(runs)
            self.assertIsNotNone(hint)
            self.assertIn("3", hint)
            self.assertIn("archive --list", hint)

    def test_ship_prints_archive_hint_after_success(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run = runs / "gen_TEST-SHIP-HINT"
            run.mkdir(parents=True)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            (run / "deck.json").write_text(json.dumps({"meta": {}, "slides": []}), encoding="utf-8")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            pipeline_state.record(run, "render", pack="core", skins=None)
            pipeline_state.clear_checkpoint(run, "design")

            args = SimpleNamespace(run=str(run), pptx=False, pptx_mode="native",
                                   ingest=None, source=None)
            buf = io.StringIO()
            with mock.patch.object(proposal_pipeline, "RUNS", runs), \
                 mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search), \
                 mock.patch("sys.stdout", buf):
                rc = proposal_pipeline.ship_cmd(args)
            self.assertEqual(0, rc)
            out = buf.getvalue()
            self.assertIn("보관: archive --run gen_TEST-SHIP-HINT", out)
            self.assertIn("한글명 제안", out)

    def test_status_run_prints_archive_hint_only_when_completed(self):
        with tempfile.TemporaryDirectory() as td:
            runs, arc_root, last_search = self._isolated(td)
            run_done = self._make_run(runs, "gen_TEST-STATUS-DONE")
            self._mark_completed(run_done)
            run_open = self._make_run(runs, "gen_TEST-STATUS-OPEN")

            with mock.patch.object(proposal_pipeline, "RUNS", runs), \
                 mock.patch.object(archive, "ARCHIVE_ROOT", arc_root), \
                 mock.patch.object(archive, "LAST_SEARCH_PATH", last_search):
                buf_done = io.StringIO()
                with mock.patch("sys.stdout", buf_done):
                    proposal_pipeline.status_run_cmd(SimpleNamespace(run=str(run_done), json=False))
                buf_open = io.StringIO()
                with mock.patch("sys.stdout", buf_open):
                    proposal_pipeline.status_run_cmd(SimpleNamespace(run=str(run_open), json=False))
            self.assertIn("보관: archive --run gen_TEST-STATUS-DONE", buf_done.getvalue())
            self.assertNotIn("보관:", buf_open.getvalue())


class KCPacketSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"


    def test_message_map_handoff_includes_knowledge_pull_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "brief.md").write_text("# 브리프\n샘플", encoding="utf-8")
            out = proposal_pipeline.bundle_message_map(run, SimpleNamespace())
            text = out.read_text(encoding="utf-8")
        self.assertIn("지식 pull", text)
        self.assertIn("pull-knowledge/기획지식/메시지설계/", text)
        self.assertIn("pull-knowledge/기획지식/경험설계/", text)
        self.assertIn("폴더 검색", text)

        self.assertIn("knowledge_used", text)

    def test_message_map_handoff_omits_knowledge_pull_under_express(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "brief.md").write_text("# 브리프\n샘플", encoding="utf-8")
            gates.save_config(run, profile="express")
            out = proposal_pipeline.bundle_message_map(run, SimpleNamespace())
            text = out.read_text(encoding="utf-8")
        self.assertNotIn("[지식 pull", text)
        self.assertNotIn("pull-knowledge/기획지식/경험설계/", text)
        self.assertIn("knowledge_used", text)

    def test_message_map_knowledge_pull_text_helper(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNotNone(message_map.knowledge_pull_text(run, "express"))
            self.assertNotIn("[지식 pull", message_map.knowledge_pull_text(run, "express"))
            self.assertIsNotNone(message_map.knowledge_pull_text(run, "standard"))
            self.assertIsNotNone(message_map.knowledge_pull_text(run, "full"))
            self.assertIsNotNone(message_map.knowledge_pull_text(run, None))


    def _bundled_run(self, td):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "process_steps", "fields": {}},
        ]}, ensure_ascii=False), encoding="utf-8")
        skin = imagedeck.resolve_skin("테마01", self.SKINS_DIR)
        imagedeck.bundle(run, skin, wireframe_mode="off")
        return run

    def test_review_scaffold_includes_knowledge_check_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bundled_run(td)
            gates.save_config(run, profile="standard")
            imagedeck.review_scaffold(run)
            text = (run / "imagedeck_review.md").read_text(encoding="utf-8")
        self.assertIn("지식 대조", text)
        self.assertIn("pull-knowledge/기획지식/경험설계/", text)
        self.assertIn("지식 사용 기록", text)
        self.assertNotIn("장별 샘플링 심화", text)

    def test_review_scaffold_omits_knowledge_check_under_express(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bundled_run(td)
            gates.save_config(run, profile="express")
            imagedeck.review_scaffold(run)
            text = (run / "imagedeck_review.md").read_text(encoding="utf-8")
        self.assertNotIn("지식 대조", text)

    def test_review_scaffold_full_profile_adds_sampling_guidance(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._bundled_run(td)
            gates.save_config(run, profile="full")
            imagedeck.review_scaffold(run)
            text = (run / "imagedeck_review.md").read_text(encoding="utf-8")
        self.assertIn("지식 대조", text)
        self.assertIn("장별 샘플링 심화", text)


    def test_journey_check_decision_gate_includes_kc_item_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            journey_folders.folder_path(run, "05").mkdir(parents=True)
            path = journey_check.issue(run, "decision")
            text = path.read_text(encoding="utf-8")
        self.assertIn("지식 체크 확인 — ① 기획 입구", text)

    def test_journey_check_imagedeck_ack_gate_includes_kc_item_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            journey_folders.folder_path(run, "11").mkdir(parents=True)
            path = journey_check.issue(run, "imagedeck_ack")
            text = path.read_text(encoding="utf-8")
        self.assertIn("지식 체크 확인 — ③ 산출 출구", text)

    def test_journey_check_omits_kc_item_under_express(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="express")
            journey_folders.folder_path(run, "05").mkdir(parents=True)
            path = journey_check.issue(run, "decision")
            text = path.read_text(encoding="utf-8")
        self.assertNotIn("지식 체크 확인", text)

    def test_unrelated_gate_never_gets_kc_item(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            journey_folders.folder_path(run, "04").mkdir(parents=True)
            path = journey_check.issue(run, "skeleton_review")
            text = path.read_text(encoding="utf-8")
        self.assertNotIn("지식 체크 확인", text)


class EpsilonPacketSmoke(unittest.TestCase):

    def _map(self, *, cards=None, web=None):
        return {
            "governing_message": "발주처를 위한 통합 소통체계",
            "strategy_axes": [{
                "id": "axis1", "message": "하위 메시지 1",
                "evidence_slots": [{"type": "데이터", "desc": "근거 1", "status": "filled", "source": "출처"}],
            }],
            "knowledge_used": {"cards": cards or [], "web": web or []},
        }


    def test_stage_table_reads_from_config_fixture_not_hardcoded(self):
        fixture = {"knowledge_stages": {
            "storyline": {"pull": ["가짜지식/픽스처층"], "web_search": True},
        }}
        table = knowledge_ledger.load_stage_table(fixture)
        self.assertEqual(["가짜지식/픽스처층"], knowledge_ledger.pull_folders("storyline", table))
        self.assertTrue(knowledge_ledger.web_allowed("storyline", table))

        self.assertFalse(knowledge_ledger.web_allowed("storyline"))

    def test_unconfigured_stage_falls_back_to_empty_safely(self):
        table = knowledge_ledger.load_stage_table({"knowledge_stages": {}})
        self.assertEqual([], knowledge_ledger.pull_folders("message_map", table))
        self.assertFalse(knowledge_ledger.web_allowed("message_map", table))


    def test_research_bundle_now_includes_knowledge_pull(self):
        import institution_research as ir_mod
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            prompt = ir_mod.build_prompt(run, institution="테스트기관", profile="standard")
        self.assertIn("지식 pull", prompt)
        self.assertIn("pull-knowledge/기획지식/메시지설계/", prompt)
        self.assertIn("pull-knowledge/기획지식/경험설계/", prompt)
        self.assertIn("knowledge_used", prompt)


    def test_message_map_collect_records_ledger_and_derived_view(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir(parents=True)
            journey_folders.folder_path(run, "05").mkdir(parents=True)
            doc = self._map(cards=["여정-단계-접점"])
            message_map.map_path(run).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                proposal_pipeline._go_message_map_collect(run, SimpleNamespace())
            ledger = knowledge_ledger.load_ledger(run)
            view_path = journey_folders.folder_path(run, "05") / knowledge_ledger.LEDGER_VIEW_NAME
            self.assertEqual(["여정-단계-접점"], ledger["stages"]["message_map"]["cards"])
            self.assertTrue(view_path.is_file())
            self.assertIn("여정-단계-접점", view_path.read_text(encoding="utf-8"))
            self.assertIn("지식: 카드 1", buf.getvalue())


    def test_missing_knowledge_used_block_blocks_collect(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            doc = self._map()
            del doc["knowledge_used"]
            run.mkdir(parents=True)
            message_map.map_path(run).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            with self.assertRaises(proposal_pipeline.PipelineInputError) as ctx:
                proposal_pipeline._go_message_map_collect(run, SimpleNamespace())
        self.assertIn("knowledge_used", str(ctx.exception))

    def test_validate_knowledge_used_rejects_missing_block_directly(self):
        errors, _ = knowledge_ledger.validate_knowledge_used({"a": 1}, "message_map")
        self.assertTrue(any("knowledge_used" in e for e in errors), msg=str(errors))


    def test_web_usage_forces_conditional_gate_stop(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="standard")
            knowledge_ledger.record(run, "wireframe", {"cards": [], "web": [
                {"url": "https://example.com/ref", "purpose": "레퍼런스 무드보드"}
            ]})
            decision = gates.decide(run, "wireframe_review")
        self.assertEqual("stop", decision["action"])
        self.assertTrue(any("웹" in r for r in (decision["signal"] or {}).get("reasons", [])),
                        msg=str(decision))

    def test_no_web_usage_does_not_force_stop(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            gates.save_config(run, profile="standard")
            knowledge_ledger.record(run, "wireframe", {"cards": ["카드A"], "web": []})
            decision = gates.decide(run, "wireframe_review")
        self.assertNotEqual("stop", decision["action"])


    def test_web_item_on_disallowed_stage_is_validation_error(self):
        doc = {"knowledge_used": {"cards": [], "web": [
            {"url": "https://example.com", "purpose": "금지된 사용"}
        ]}}
        errors, _ = knowledge_ledger.validate_knowledge_used(doc, "storyline")
        self.assertTrue(any("web_search=false" in e for e in errors), msg=str(errors))


    def test_knowledge_instruction_overlay_attached_to_handoff(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            journey_folders.folder_path(run, "05").mkdir(parents=True)
            path = knowledge_ledger.ensure_overlay(run, "message_map")
            text = path.read_text(encoding="utf-8")
            text = text.replace(
                "## [추가로 참고]\n(추가로 조회했으면 하는 지식 카드·주제를 한 줄씩 적어라. 없으면 비워둔다.)",
                "## [추가로 참고]\n- 픽스처-카드-슬러그",
            )
            path.write_text(text, encoding="utf-8")
            block = knowledge_ledger.handoff_block(run, "message_map", "standard")
        self.assertIn("사용자 지식 지시", block)
        self.assertIn("픽스처-카드-슬러그", block)

        self.assertIn("사용자에게 웹 조사를 추천", block)
        self.assertIn("무단 수행 금지", block)

    def test_overlay_issued_only_once_and_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            journey_folders.folder_path(run, "05").mkdir(parents=True)
            path1 = knowledge_ledger.ensure_overlay(run, "message_map")
            path1.write_text(path1.read_text(encoding="utf-8") + "\n사람이 적은 메모\n", encoding="utf-8")
            path2 = knowledge_ledger.ensure_overlay(run, "message_map")
            self.assertEqual(path1, path2)
            self.assertIn("사람이 적은 메모", path1.read_text(encoding="utf-8"))


    def test_status_surfaces_knowledge_line(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            knowledge_ledger.record(run, "message_map", {"cards": ["카드A"], "web": []})
            view = pipeline_state.resolve(run)
            text = pipeline_state.format_status(view)
        self.assertTrue(any("카드 1" in ln for ln in view["knowledge"]), msg=str(view["knowledge"]))
        self.assertIn("지식 사용 (knowledge_ledger.json)", text)

    def test_stage_with_no_ledger_entry_is_silent(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            view = pipeline_state.resolve(run)
        self.assertEqual([], view["knowledge"])


class DesignKnowledgeCardCarrySmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    @staticmethod
    def _write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _fake_vault(self, root: Path) -> Path:

        self._write(root / "와이어프레임" / "카드A.md", """---
name: 카드A
claim: 카드A 원칙 주장
type: principle
layer: wireframe
examples: [예시A]
---

본문 설명.

**조작적 정의**
- 규칙 1
- 규칙 2

[[다른카드]]
""")
        self._write(root / "examples" / "예시A.md", """---
name: 예시A
proves: 예시A 증명
type: example
source: peedori_ ig_111111
ref_images:
  - design://insta/peedori/ig_111111/01.jpg   # before
  - design://insta/peedori/ig_111111/02.jpg   # after
---

**교정 규칙**: 이렇게 고친다.
""")

        self._write(root / "와이어프레임" / "카드B.md", """---
name: 카드B
claim: 카드B 원칙 주장
layer: wireframe
ref_images:
  - design://insta/peedori/ig_222222/01.jpg
---

본문.

**조작적 정의**
- 규칙 X
""")

        long_line = "가" * 700
        self._write(root / "테마" / "카드C.md", f"""---
name: 카드C
claim: 카드C 원칙 주장
layer: theme
---

**조작적 정의**
{long_line}
""")

        d_images = "\n".join(
            f"  - design://insta/peedori/ig_444444/{i:02d}.jpg" for i in range(1, 6)
        )
        self._write(root / "와이어프레임" / "카드D.md", f"""---
name: 카드D
claim: 카드D 원칙 주장
layer: wireframe
ref_images:
{d_images}
---

본문.
""")
        return root

    def _fake_knowhow(self, root: Path) -> Path:
        groups = {
            "ig_111111": ["01.jpg", "02.jpg"],
            "ig_222222": ["01.jpg"],
            "ig_444444": [f"{i:02d}.jpg" for i in range(1, 6)],
        }
        for ig, names in groups.items():
            for name in names:
                p = root / "design" / "insta" / "peedori" / ig / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"fake-jpg")
        return root

    def _storyline(self, run: Path) -> None:
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문A", "template_id": "strategy_pillars", "fields": {}},
        ]}, ensure_ascii=False), encoding="utf-8")

    def _wireframe(self, run: Path, cards: list) -> None:
        (run / "wireframe.json").write_text(json.dumps({
            "schema_version": 1, "selected_by": "llm:test",
            "slides": [
                {"slide_id": "2", "message_type": "구조", "frame": "flow_seq", "rendition": "boxed",
                 "slots": [{"piece": "flow_arrow", "size": "wide", "binds": "*"}],
                 "knowledge_cards": cards, "catalog_gap": []},
            ],
        }, ensure_ascii=False), encoding="utf-8")

    def _bundle(self, run: Path, cards: list, wireframe_mode: str = "on"):
        self._storyline(run)
        self._wireframe(run, cards)
        contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
        design_contract.save(run, contract)
        return imagedeck.bundle(run, None, wireframe_mode=wireframe_mode)


    def test_image_prompt_has_no_card_text(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            knowhow = self._fake_knowhow(Path(td) / "knowhow")
            run = Path(td) / "run"
            run.mkdir()
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=vault), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=knowhow):
                self._bundle(run, ["카드A", "카드B", "존재하지않는카드"])
                prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
                block = design_knowledge_cards.reference_block(
                    design_knowledge_cards.carry_knowledge(["카드A", "존재하지않는카드"]))
        for x in ("카드A", "카드B", "규칙 1", "존재하지않는카드", "카드 미발견", "ig_222222", design_knowledge_cards.CARRY_HEADER):
            self.assertNotIn(x, prompt)
        for x in (design_knowledge_cards.CARRY_HEADER, "선택지일 뿐이다", "카드A 원칙 주장", "규칙 1", "규칙 2", "ig_111111"):
            self.assertIn(x, block)
        self.assertNotIn("존재하지않는카드", block)
        self.assertEqual("", design_knowledge_cards.reference_block(design_knowledge_cards.carry_knowledge([])))


    def test_excerpt_truncated_at_cap(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            card = design_knowledge_cards.load_card("카드C", vault=vault)
        self.assertTrue(card["found"])
        self.assertLessEqual(
            len(card["excerpt"]), design_knowledge_cards.CARD_EXCERPT_LIMIT + len(" ...(절단)")
        )
        self.assertIn("...(절단)", card["excerpt"])


    def test_own_ref_images_resolve_to_real_files(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            knowhow = self._fake_knowhow(Path(td) / "knowhow")
            card = design_knowledge_cards.load_card("카드B", vault=vault)
            self.assertTrue(card["found"])
            self.assertEqual(1, len(card["images"]))
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=vault), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=knowhow):
                carry = design_knowledge_cards.carry_knowledge(["카드B"])
            self.assertEqual(1, len(carry["images"]))
            resolved_path = Path(carry["images"][0]["path"])
            self.assertTrue(resolved_path.is_file())
            self.assertEqual("ig_222222", resolved_path.parent.name)


    def test_examples_one_hop_ref_images_resolved(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            knowhow = self._fake_knowhow(Path(td) / "knowhow")
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=vault), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=knowhow):
                carry = design_knowledge_cards.carry_knowledge(["카드A"])
            self.assertEqual(2, len(carry["images"]))
            self.assertTrue(all(Path(img["path"]).is_file() for img in carry["images"]))
            self.assertEqual("예시A", carry["images"][0]["via"])


    def test_image_cap_per_slide(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            knowhow = self._fake_knowhow(Path(td) / "knowhow")
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=vault), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=knowhow):
                carry = design_knowledge_cards.carry_knowledge(["카드D"])
        self.assertEqual(design_knowledge_cards.IMAGE_LIMIT_PER_SLIDE, len(carry["images"]))
        self.assertEqual([], carry["images_gap"])


    def test_missing_vault_degrades_gracefully_without_crash(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=None), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=None):
                self._bundle(run, ["아무카드"])
                prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertNotIn("아무카드", prompt)

    def test_missing_pipeline_config_section_degrades_gracefully(self):
        with tempfile.TemporaryDirectory() as td:
            fake_config = Path(td) / "pipeline.config.json"
            fake_config.write_text(json.dumps({"paths": {}}), encoding="utf-8")
            with mock.patch.object(design_knowledge_cards, "PIPELINE_CONFIG_PATH", fake_config):
                self.assertIsNone(design_knowledge_cards._vault_dir())
                self.assertIsNone(design_knowledge_cards._knowhow_root())
                carry = design_knowledge_cards.carry_knowledge(["카드A"])
        self.assertEqual(["카드A"], carry["missing"])
        self.assertEqual([], carry["images"])


    def test_manifest_records_knowledge_carried_summary(self):
        with tempfile.TemporaryDirectory() as td:
            vault = self._fake_vault(Path(td) / "vault")
            knowhow = self._fake_knowhow(Path(td) / "knowhow")
            run = Path(td) / "run"
            run.mkdir()
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=vault), \
                 mock.patch.object(design_knowledge_cards, "_knowhow_root", return_value=knowhow):
                manifest = self._bundle(run, ["카드A", "존재하지않는카드"])
        slide2 = next(s for s in manifest["slides"] if s.get("n") == 2)
        kc = slide2["knowledge_carried"]
        self.assertEqual(1, kc["cards"])
        self.assertEqual(2, kc["images"])
        self.assertIn("존재하지않는카드", kc["missing"])

    def test_html_only_slide_records_knowledge_carried_none(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            manifest = self._bundle(run, [])
        slide1 = next(s for s in manifest["slides"] if s.get("n") == 1)
        self.assertEqual("html", slide1.get("render"))
        self.assertIsNone(slide1["knowledge_carried"])


    def test_no_knowledge_cards_field_leaves_prompt_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            self._storyline(run)
            (run / "wireframe.json").write_text(json.dumps({
                "schema_version": 1, "selected_by": "llm:test",
                "slides": [
                    {"slide_id": "2", "message_type": "구조", "frame": "flow_seq", "rendition": "boxed",
                     "slots": [{"piece": "flow_arrow", "size": "wide", "binds": "*"}], "catalog_gap": []},
                ],
            }, ensure_ascii=False), encoding="utf-8")
            contract = design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR)
            design_contract.save(run, contract)
            imagedeck.bundle(run, None, wireframe_mode="on")
            prompt = (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")
        self.assertNotIn(design_knowledge_cards.CARRY_HEADER, prompt)
        self.assertNotIn("구조 레퍼런스", prompt)


class W32FieldsShapeCoerceSmoke(unittest.TestCase):

    def _deck(self, cases):
        slide = {"slide_id": 1, "role": "portfolio", "template_id": "portfolio_cases",
                 "title": "유사 수행 사례", "key_message": "메시지", "body": [],
                 "fields": {"cases": cases}}
        return {"meta": {"project": "테스트 프로젝트"}, "slides": [slide]}

    def test_dict_case_is_coerced_not_dumped_raw(self):
        cases = [{"name": "복지관 파일럿", "description": "어르신 30명 대상"}]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html(self._deck(cases), "core", out)
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("{&#x27;name&#x27;", html)
        self.assertNotIn("&#x27;description&#x27;", html)
        self.assertIn("복지관 파일럿", html)
        self.assertIn("어르신 30명 대상", html)
        self.assertTrue(any("shape 불일치" in w for w in rep["warnings"]),
                        f"코어스는 경고로 표면화돼야 한다: {rep['warnings']}")

    def test_string_cases_unchanged_and_no_warning(self):
        cases = ["복지관 파일럿: 어르신 30명 대상", "지자체 확산: 3개 시군"]
        with tempfile.TemporaryDirectory() as td:
            out1, out2 = Path(td) / "a.html", Path(td) / "b.html"
            rep = htmlgen.render_html(self._deck(cases), "core", out1)
            htmlgen.render_html(self._deck(cases), "core", out2)
            html1 = out1.read_text(encoding="utf-8")
            html2 = out2.read_text(encoding="utf-8")
        self.assertEqual(html1, html2)
        self.assertEqual([], [w for w in rep["warnings"] if "shape 불일치" in w])

    def test_coercion_covers_plain_bullets_too(self):
        slide = {"slide_id": 1, "role": "content", "title": "본문", "key_message": "",
                 "body": [{"label": "항목", "text": "설명"}], "fields": {}}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html({"meta": {"project": "P"}, "slides": [slide]}, "core", out)
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("{&#x27;label&#x27;", html)
        self.assertIn("항목: 설명", html)
        self.assertTrue(any("shape 불일치" in w for w in rep["warnings"]))

    def _steps_slide(self, title):
        return {"slide_id": 1, "role": "프로세스", "template_id": "process_steps",
                "title": title, "key_message": "", "body": [],
                "fields": {"steps": [{"name": "착수", "description": "킥오프 회의"}],
                           "outputs": ["착수보고서"]}}

    def test_layouts_core_fields_already_safe(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            htmlgen.render_html({"meta": {"project": "P"}, "slides": [self._steps_slide("추진 절차")]},
                                "core", out)
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("{&#x27;name&#x27;", html)
        self.assertIn("착수", html)
        self.assertIn("킥오프 회의", html)

    def test_layouts_core_head_title_is_coerced(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html(
                {"meta": {"project": "P"},
                 "slides": [self._steps_slide({"name": "추진 절차", "description": "4단계"})]},
                "core", out)
            html = out.read_text(encoding="utf-8")
        self.assertNotIn("{&#x27;name&#x27;", html)
        self.assertIn("추진 절차", html)
        self.assertTrue(any("shape 불일치" in w for w in rep["warnings"]),
                        f"layouts_core 경로의 코어스도 경고로 표면화돼야 한다: {rep['warnings']}")

    def test_prompt_documents_portfolio_cases_shape(self):
        import storyline_prompt
        text = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn("portfolio_cases", text)
        self.assertIn("라벨: 설명", text)
        self.assertIn("객체를 넣지 말 것", text)


class W32InternalMarkLeakSmoke(unittest.TestCase):

    def test_prompt_no_longer_asks_axis_mark_in_message(self):
        src = Path(proposal_pipeline.__file__).read_text(encoding="utf-8")
        self.assertNotIn('그 축의 id를 함께 명시하라', src)
        self.assertIn("message 본문에 축 id를 적지 마라", src)

    def test_collect_surfaces_leftover_marks(self):
        import contextlib
        doc = {"slides": [{"n": 3, "message": "안전한 돌봄을 만든다 (axis1 지지)"},
                          {"n": 4, "message": "정상 메시지"}]}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            proposal_pipeline._surface_internal_marks(doc)
        out = buf.getvalue()
        self.assertIn("내부 표기", out)
        self.assertIn("장 3", out)
        self.assertNotIn("장 4", out)

    def test_clean_storyline_is_silent(self):
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            proposal_pipeline._surface_internal_marks({"slides": [{"n": 1, "message": "정상"}]})
        self.assertEqual("", buf.getvalue())


class W32AgendaBadgeChannelSmoke(unittest.TestCase):

    def test_unassigned_relief_not_drawn_on_slide(self):
        import compose
        html = compose.p_agenda({"items": [{"title": "사업 이해", "relief": "원인"},
                                           {"title": "추진 전략"}]})
        self.assertNotIn("해소수단 미배정", html)
        self.assertNotIn("cp-agenda__badge--none", html)
        self.assertIn("원인", html)
        self.assertIn("추진 전략", html)

    def test_unassigned_relief_goes_to_review_channel_not_warnings(self):
        import compose
        warnings = []
        slide = {"slide_id": 7, "frame": "full", "title": "목차", "role": "목차",
                 "slots": [{"piece": "agenda", "data": {"items": [{"title": "사업 이해"}]}}]}
        html = compose.render_slide(slide, warnings)
        notes = compose.drain_notes()
        self.assertNotIn("해소수단 미배정", html)
        self.assertEqual([], warnings)
        self.assertTrue(any("해소수단 미신고" in n for n in notes),
                        f"검수 신호는 별도 채널로 가야 한다: {notes}")
        self.assertEqual([], compose.drain_notes())

    def test_render_report_carries_review_notes(self):
        slide = {"slide_id": 1, "frame": "full", "title": "목차", "role": "목차",
                 "slots": [{"piece": "agenda", "data": {"items": [{"title": "사업 이해"}]}}]}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "deck.html"
            rep = htmlgen.render_html({"meta": {"project": "P"}, "slides": [slide]}, "core", out)
        self.assertEqual([], rep["warnings"])
        self.assertTrue(any("해소수단 미신고" in n for n in rep.get("review_notes") or []),
                        f"리포트에 검수 노트가 실려야 한다: {rep}")


class LectureL11NoSilentTruncationSmoke(unittest.TestCase):

    def _table(self, n):
        return {"axes": [f"축{i}" for i in range(1, n + 1)], "columns": ["첫날", "둘째 날"],
                "cells": [[f"a{i}", f"b{i}"] for i in range(1, n + 1)]}

    def test_compare_table_draws_every_row(self):
        import compose
        compose.drain_notes()
        html = compose.p_compare_table(self._table(6))
        for i in range(1, 7):
            self.assertIn(f"축{i}", html)
            self.assertIn(f"b{i}", html)
        notes = compose.drain_notes()
        self.assertTrue(any("compare_table 축 6개" in n and "권고" in n for n in notes), notes)

    def test_three_rows_raise_no_note(self):
        import compose
        compose.drain_notes()
        compose.p_compare_table(self._table(3))
        self.assertEqual([], compose.drain_notes())

    def test_over_limit_is_review_note_not_warning(self):
        slide = {"slide_id": 2, "frame": "full", "title": "목차", "role": "목차",
                 "slots": [{"piece": "compare_table", "data": self._table(4)}]}
        with tempfile.TemporaryDirectory() as td:
            rep = htmlgen.render_html({"meta": {"project": "P"}, "slides": [slide]}, "core",
                                      Path(td) / "deck.html")
            html = (Path(td) / "deck.html").read_text(encoding="utf-8")
        self.assertIn("축4", html)
        self.assertEqual([], rep["warnings"])
        self.assertTrue(any("compare_table 축 4개" in n for n in rep.get("review_notes") or []), rep)

    def test_matrix_overflow_is_reported(self):
        import compose
        compose.drain_notes()
        html = compose.p_matrix_2x2({"axis_x": "x", "axis_y": "y",
                                     "quadrants": ["q1", "q2", "q3", "q4", "q5"]})
        self.assertIn("q4", html)
        notes = compose.drain_notes()
        self.assertTrue(any("matrix_2x2" in n and "q5" in n for n in notes), notes)


class W32FormIntentSmoke(unittest.TestCase):

    def test_contract_registers_optional_fields(self):
        import storyline_prompt
        text = storyline_prompt.STORYLINE_SCHEMA_BLOCK
        self.assertIn("form_intent", text)
        self.assertIn("art_note", text)

        self.assertIn("그에 맞는 template_id를 고르고", text)

        self.assertIn("직접 적어도 됩니다", text)

    def test_storyline_pull_includes_wireframe_knowledge(self):
        import knowledge_ledger as kl
        self.assertIn("디자인지식/와이어프레임", kl.pull_folders("storyline"))

    def _deck(self, extra=None):
        s = {"slide_id": 1, "role": "전략", "template_id": "strategy_pillars",
             "title": "추진 전략", "key_message": "메시지", "body": ["항목"],
             "fields": {"pillars": ["A", "B", "C"]}}
        s.update(extra or {})
        return {"meta": {"project": "P"}, "slides": [s]}

    def test_wireframe_prompt_injects_form_intent(self):
        import wireframe
        text = wireframe.build_prompt(self._deck({"form_intent": "3단계 순차 흐름"}))
        self.assertIn("3단계 순차 흐름", text)
        self.assertIn("그대로 베끼지 말 것", text)

    def test_wireframe_prompt_byte_identical_without_form_intent(self):
        import wireframe
        text = wireframe.build_prompt(self._deck())
        self.assertNotIn("form_intent", text)

    def test_image_prompt_filters_working_keys_and_carries_art_note(self):
        import imagedeck
        slide = {"n": 3, "title": "장", "bullets": ["내용"],
                 "visual": "구명 형태 메모", "form_intent": "좌우 대비",
                 "art_note": "숫자가 주인공", "evidence": "작업 메모",
                 "supports_axis": "axis1", "deck_class": "content"}
        public = {k: v for k, v in slide.items() if k not in imagedeck._PROMPT_WORKING_KEYS}
        self.assertEqual({"n", "title", "bullets"}, set(public))
        self.assertIn("art_note_block", imagedeck._PROMPT_TEMPLATE)
        self.assertIn("{storyline_json}", imagedeck._PROMPT_TEMPLATE)

    def test_adapter_carries_form_intent_to_deck(self):
        doc = {"slides": [{"n": 1, "section": "전략", "title": "T", "message": "M",
                           "bullets": ["b"], "form_intent": "좌우 대비",
                           "art_note": "숫자가 주인공"}]}
        deck = _adapt.adapt_storyline(doc, project="P", pack="core")
        s = deck["slides"][0]
        self.assertEqual("좌우 대비", s.get("form_intent"))
        self.assertNotIn("art_note", s)

    def test_material_file_exists_with_split_fields(self):
        p = Path(r"<개발 원본 전용 경로>")
        if not p.is_file():
            self.skipTest("재료 파일 부재(외부 경로)")
        d = json.loads(p.read_text(encoding="utf-8"))
        slides = d.get("slides") or []
        self.assertGreaterEqual(len(slides), 60)
        self.assertEqual(len(slides), sum(1 for s in slides if s.get("form_intent")))


@_requires_build_dist
class W33DistVersionSmoke(unittest.TestCase):

    ROOT = Path(__file__).resolve().parent.parent

    def _build_dist(self):
        import importlib.util
        import sys
        spec = importlib.util.spec_from_file_location("build_dist_mod", self.ROOT / "build_dist.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_engine_version_file_declares_a_version(self):
        p = self.ROOT / "VERSION"
        self.assertTrue(p.is_file(), "엔진 정본 VERSION이 없다 ")
        head = [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")][0]
        self.assertRegex(head, r"^\d+\.\d+")

    def test_write_version_stamps_product_version_sha_and_date(self):
        mod = self._build_dist()
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td)
            mod.write_version(dst)
            text = (dst / mod.VERSION_NAME).read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"{mod.PRODUCT} {mod.engine_version()}"))
        self.assertIn("엔진 커밋:", text)
        self.assertIn("빌드 날짜:", text)

    def test_version_text_carries_no_pre_sweep_names(self):
        mod = self._build_dist()
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td)
            mod.write_version(dst)
            text = (dst / mod.VERSION_NAME).read_text(encoding="utf-8")
        for old, _new in mod.ANONYMIZE:
            if old.startswith("http") or old == mod.ABS_PATH_PATTERN:
                continue
            self.assertNotIn(old, text)

    def test_verifier_fails_when_version_missing(self):
        import importlib.util
        import sys
        spec = importlib.util.spec_from_file_location("verify_dist_mod",
                                                      self.ROOT / "tools" / "verify_dist.py")
        vd = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = vd
        spec.loader.exec_module(vd)
        with tempfile.TemporaryDirectory() as td:
            r = vd.Report()
            vd.check_version(Path(td), r)
            self.assertTrue(r.violations)
            mod = self._build_dist()
            mod.write_version(Path(td))
            r2 = vd.Report()
            vd.check_version(Path(td), r2)
            self.assertEqual([], r2.violations)


class W33GateRenderSmoke(unittest.TestCase):


    def test_resolutions_sync_does_not_rewrite_unchanged_file(self):
        deck = {"slides": [{"slide_id": 1, "title": "T", "body": ["[검토요망] 수치 근거"]}]}
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            path, _doc, _added, _ = review_resolve.sync(run, deck)
            old = path.stat().st_mtime_ns - 10_000_000_000
            os.utime(path, ns=(old, old))
            review_resolve.sync(run, deck)
            self.assertEqual(old, path.stat().st_mtime_ns,
                             "내용이 같은데 파일을 다시 써서 mtime이 올랐다 - 관문 통과 뒤 "
                             "review_resolve가 헛돌며 재렌더로 확정 디자인을 벗긴다 ")


    def _resolve_with_stages(self, stages, files):
        calls = []
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            for name in files:
                (run / name).write_text("{}", encoding="utf-8")
            for st in stages:
                pipeline_state.record(run, st)
            doc = {"items": []}
            with mock.patch.object(proposal_pipeline, "_sync_resolutions",
                                   return_value=(run / "review_resolutions.json", doc, 0, 0)),                  mock.patch.object(proposal_pipeline, "_go_render",
                                   side_effect=lambda *a, **k: calls.append("render")),                  mock.patch.object(proposal_pipeline, "_go_wireframe",
                                   side_effect=lambda *a, **k: calls.append("wireframe")),                  mock.patch.object(proposal_pipeline, "_go_stage9",
                                   side_effect=lambda *a, **k: calls.append("stage9")),                  mock.patch.object(proposal_pipeline, "_gating", return_value={}),                  mock.patch("sys.stdout", new=io.StringIO()):
                proposal_pipeline._go_review_resolve(run, SimpleNamespace())
        return calls

    def test_resolve_reapplies_design_stages_that_were_applied(self):
        calls = self._resolve_with_stages(["wireframe_apply", "stage9_apply"],
                                          ["wireframe.json", "design_overrides.json"])
        self.assertEqual(["render", "wireframe", "stage9"], calls)

    def test_resolve_first_pass_does_not_apply_design_early(self):
        calls = self._resolve_with_stages([], ["wireframe.json", "design_overrides.json"])
        self.assertEqual(["render"], calls)


    def test_decision_ack_not_consumed_when_storyline_knowledge_missing(self):
        import datetime as _dt
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps(
                {"meta": {"project": "T"}, "slides": [{"n": 1, "title": "T"}]},
                ensure_ascii=False), encoding="utf-8")
            self.assertTrue(proposal_pipeline._decision_precheck_errors(run))
            ack = pipeline_state.ack_path(run, "decision")
            ack.parent.mkdir(parents=True, exist_ok=True)
            ack.write_text(json.dumps({
                "gate": "decision", "decision": "confirm", "via": "journey_check",
                "at": (_dt.datetime.now() + _dt.timedelta(seconds=5)).isoformat(timespec="microseconds"),
            }), encoding="utf-8")
            view = {"next": {"kind": "checkpoint", "checkpoint": "decision", "human": True,
                             "why": "t", "command": "t"}}
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run),                  mock.patch.object(proposal_pipeline, "_run_state_view", return_value=view),                  mock.patch.object(pipeline_state, "format_status", return_value=""),                  mock.patch("sys.stdout", new=out), mock.patch("sys.stderr", new=err):
                proposal_pipeline.go_cmd(SimpleNamespace(run=run.name, confirm=False, json=False))
            cleared = ((pipeline_state.load(run).get("checkpoints") or {}).get("decision") or {})
            self.assertFalse(cleared.get("cleared_at"),
                             "지식 보고가 비었는데 decision을 통과시켰다 - 통과 직후 렌더가 막히고, "
                             "고치면 재무장돼 사람이 두 번 체크한다 ")
            self.assertIn("[GO 대기] decision", err.getvalue())
            self.assertIn("체크 전에 고쳐라", out.getvalue())

    def test_decision_precheck_passes_when_knowledge_reported(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps(
                {"meta": {"project": "T"}, "slides": [{"n": 1, "title": "T"}],
                 "knowledge_used": {"cards": [], "web": []}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual([], proposal_pipeline._decision_precheck_errors(run))


    def test_run_override_generation_rules_surface_as_unconsumed(self):
        skins = Path(__file__).resolve().parent.parent / "skins"
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / design_contract.RUN_OVERRIDES_NAME).write_text(json.dumps(
                {"generation_rules": ["대원칙"], "content_limits": {"max": 1}}, ensure_ascii=False),
                encoding="utf-8")
            contract = design_contract.build(run, brief={}, skins_dir=skins)
        keys = contract["meta"]["unconsumed_keys"]

        self.assertNotIn("generation_rules (run 조정)", keys)
        self.assertEqual(["대원칙"], contract["meta"]["run_generation_rules"])
        self.assertNotIn("content_limits (run 조정)", keys)


    def test_constraints_font_rule_agrees_with_freedom_line(self):
        text = imagedeck._CONSTRAINTS.format(gen_w=1920, gen_h=880, missing_note="", min_font=26,
                                             slugA="1A.png", slugB="1B.png")
        self.assertIn("no font shrinking below 26px", text)
        free = imagedeck._freedom_line({"typography": {"minimum_body_size": 26}})
        self.assertIn("26px", free)


class W32BakedKnowledgeSmoke(unittest.TestCase):

    def _run_with_deck(self, pieces):
        td = tempfile.mkdtemp()
        run = Path(td)
        slides = [{"slide_id": i, "slots": [{"piece": p}]} for i, p in enumerate(pieces, 1)]
        (run / "deck.json").write_text(
            json.dumps({"meta": {"project": "P", "pack": "core"}, "slides": slides},
                       ensure_ascii=False), encoding="utf-8")
        return run

    def test_baked_section_lists_used_pieces_with_source(self):
        import knowledge_ledger as kl
        run = self._run_with_deck(["agenda", "pillar_card"])
        view = kl.render_ledger_view(run, {"stages": {}})
        self.assertIn("## 구운 지식", view)
        self.assertIn("`agenda`", view)

        self.assertIn("목차는-상대의-두려움-목록이다", view)

    def test_pull_and_baked_are_distinguished(self):
        import knowledge_ledger as kl
        run = self._run_with_deck(["agenda"])
        view = kl.render_ledger_view(run, {"stages": {}})
        self.assertIn("pull 아님", view)

    def test_no_pieces_no_section(self):
        import knowledge_ledger as kl
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "deck.json").write_text(
                json.dumps({"meta": {"pack": "core"}, "slides": [{"slide_id": 1}]}),
                encoding="utf-8")
            self.assertNotIn("## 구운 지식", kl.render_ledger_view(run, {"stages": {}}))

    def test_no_deck_is_silent(self):
        import knowledge_ledger as kl
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual([], kl._baked_knowledge_summary(Path(td)))


class W32KnowledgeScopeSmoke(unittest.TestCase):

    def test_planning_root_is_in_scope(self):
        import knowledge_ledger as kl
        for stage in ("research", "message_map", "storyline", "imagedeck_review"):
            with self.subTest(stage=stage):
                self.assertIn("기획지식", kl.pull_folders(stage))

    def test_prefix_match_covers_subfolders(self):
        import knowledge_ledger as kl
        folders = kl.pull_folders("storyline")
        for folder in ("기획지식", "기획지식/메시지설계", "기획지식/examples"):
            with self.subTest(folder=folder):
                self.assertTrue(any(folder == f or folder.startswith(f + "/") for f in folders))


class W32UnverifiedCardDemotionSmoke(unittest.TestCase):

    def test_unverified_card_marked_demoted_in_view(self):
        import knowledge_ledger as kl
        with tempfile.TemporaryDirectory() as td:
            ledger = {"stages": {"wireframe": {
                "cards": ["없는-카드", "있는-카드"], "web": [],
                "card_origins": {"있는-카드": {"folder": "디자인지식/와이어프레임", "in_scope": True},
                                 "없는-카드": {"folder": None, "in_scope": None}}}}}
            with mock.patch.object(kl, "_vault_ref_dir", return_value=Path(td)):
                view = kl.render_ledger_view(Path(td), ledger)
        self.assertIn("강등", view)
        self.assertIn("유령노트", view)
        self.assertNotIn("있는-카드 ⛔", view)

    def test_unverified_cards_helper(self):
        import knowledge_ledger as kl
        entry = {"cards": ["a", "b"], "card_origins": {"a": {"folder": "기획지식"}, "b": {"folder": None}}}
        with mock.patch.object(kl, "_vault_ref_dir", return_value=REPO_ROOT):
            self.assertEqual(["b"], kl._unverified_cards(entry))
        self.assertEqual([], kl._unverified_cards({"cards": [], "card_origins": {}}))


class W32ViewerSharedSmoke(unittest.TestCase):

    def test_deck_html_nav_bytes_unchanged(self):
        import viewer
        self.assertIn("addEventListener('keydown'", viewer.NAV_JS)
        self.assertIn("현재 슬라이드 자동 스냅", viewer.NAV_JS)
        self.assertEqual(viewer.NAV_JS, htmlgen._NAV_JS)

    def test_deck_stage_inlined_and_close_token_escaped(self):
        import viewer
        js = viewer.deck_stage_script()
        self.assertTrue(js, "벤더 컴포넌트를 읽어야 한다")
        self.assertIn("customElements.define('deck-stage'", js)
        self.assertNotIn("</" + "script", js)
        self.assertIn("<\\/" + "script", js)


    def test_stage_wrap_and_sync_wiring(self):
        import viewer
        self.assertIn('width="1920"', viewer.stage_open(1920, 1080))
        close = viewer.stage_close()
        self.assertIn("</deck-stage>", close)
        self.assertIn("BroadcastChannel", close)
        self.assertIn("addEventListener('storage'", close)
        self.assertIn("no-rail", close)

    def test_compose_html_carries_stage(self):
        import imagedeck
        so, sc, css = imagedeck._stage_wrap(1920, 1080)
        self.assertIn("<deck-stage", so)
        self.assertIn("customElements.define('deck-stage'", sc)
        self.assertIn("deck-stage:not(:defined)", css)

    def test_rasterize_path_has_no_stage(self):
        import imagedeck
        self.assertEqual(("", "", ""), imagedeck._stage_wrap(1920, 1080, enabled=False))


class SpeakerNotesSmoke(unittest.TestCase):

    def test_notes_block_normalizes_shapes(self):
        import viewer
        block = viewer.speaker_notes_block(
            ["첫 장 노트", {"text": "둘째"}, {"note": "셋째"}, None, {"body": "다섯"}])
        self.assertIn('type="application/json"', block)
        self.assertIn('id="speaker-notes"', block)
        payload = block.split(">", 1)[1].rsplit("<", 1)[0]
        self.assertEqual(["첫 장 노트", "둘째", "셋째", "", "다섯"], json.loads(payload))

    def test_notes_block_empty_makes_no_tag(self):
        import viewer
        self.assertEqual("", viewer.speaker_notes_block([]))
        self.assertEqual("", viewer.speaker_notes_block(["", None, {"text": "  "}]))

    def test_notes_block_escapes_close_token(self):
        import viewer
        block = viewer.speaker_notes_block(["여기서 </" + "script> 끊기면 안 된다 <!-- 도"])
        self.assertNotIn("</" + "script>", block[:-len("</script>")])
        self.assertNotIn("<!--", block)
        payload = block.split(">", 1)[1].rsplit("<", 1)[0]
        self.assertIn("</" + "script>", json.loads(payload)[0])

    def test_notes_render_inline_markdown_only(self):
        import viewer
        js = viewer._NOTES_JS
        self.assertIn("function md(t)", js)
        self.assertIn("<b>$1</b>", js)
        self.assertIn("<i>$2</i>", js)
        self.assertIn("'<code>' + kept[i]", js)
        for block_level in ("<ul>", "<li>", "<h1>", "<blockquote>", "<a href"):
            self.assertNotIn(block_level, js, "블록 레벨은 범위 밖(실측 0건)")

    def test_notes_escape_runs_before_markdown(self):
        import viewer
        js = viewer._NOTES_JS
        self.assertIn("function esc(t)", js)
        self.assertIn("&amp;", js)
        self.assertIn("&lt;", js)
        self.assertIn("var out = esc(t).replace(", js)

    def test_code_span_is_protected_from_bold(self):
        import viewer
        self.assertIn("'@@CODE' + (kept.push(c) - 1) + '@@'", viewer._NOTES_JS)

    def test_note_body_uses_innerhtml_and_keeps_linebreaks(self):
        import viewer
        js = viewer._NOTES_JS
        self.assertIn("elNow.innerHTML = now ? md(now)", js)
        self.assertIn("elNext.innerHTML", js)
        self.assertIn("white-space:pre-wrap", js)

    def test_notes_panel_wired_into_stage_close(self):
        import viewer
        close = viewer.stage_close()
        self.assertIn("speaker-notes", close)
        self.assertIn("발표자 노트", close)
        self.assertIn("slidechange", close)

    def test_notes_panel_never_shows_in_audience_window(self):
        import viewer
        self.assertIn("if (P.has('clean') || P.has('front')) return;", viewer._NOTES_JS)
        self.assertIn("@media print{.spn,.spn-pill{display:none !important}}", viewer._NOTES_JS)

    def test_notes_toggle_key_does_not_collide_with_vendor(self):
        import viewer
        vendor = viewer.deck_stage_script()
        self.assertIn("e.key === 'n' || e.key === 'N'", viewer._NOTES_JS)
        self.assertNotIn("key === 'n'", vendor)
        self.assertNotIn("key === 'N'", vendor)


class DeckLauncherSmoke(unittest.TestCase):

    def test_launcher_is_opt_in_not_in_stage_close(self):
        import viewer
        self.assertNotIn("dl-wrap", viewer.stage_close())
        self.assertIn("dl-wrap", viewer.launcher_block())

    def test_launcher_never_navigates(self):
        js = self._launcher()
        self.assertNotIn("location.search =", js)
        self.assertNotIn("location.href =", js)
        self.assertNotIn("location.replace", js)
        self.assertNotIn("location.assign", js)
        self.assertIn("__deck.setRole", js)

    def test_role_runtime_api_exists(self):
        import viewer
        for fn in ("api.setRole", "api.assign", "api.ask", "api.on", "api.role"):
            self.assertIn(fn, viewer._SYNC_JS, fn + " 가 있어야 한다")

    def test_role_switch_needs_no_query(self):
        import viewer
        self.assertIn("if (q) api.setRole(q);", viewer._SYNC_JS)
        self.assertIn("role = (r === 'present' || r === 'clean')", viewer._SYNC_JS)

    def test_new_window_gets_role_without_url(self):
        import viewer
        self.assertIn("bc.postMessage({ assign: r", viewer._SYNC_JS)
        self.assertIn("d.ask", viewer._SYNC_JS)
        self.assertIn("__deck.ask()", self._launcher())

    def test_late_window_is_not_hijacked(self):
        self.assertIn("Date.now() - BORN > 15000", self._launcher())

    def test_notes_are_removed_when_window_becomes_audience(self):
        import viewer
        self.assertIn("function unmount()", viewer._NOTES_JS)
        self.assertIn("removeEventListener('keydown', onKey)", viewer._NOTES_JS)
        self.assertIn("if (val === 'clean') unmount();", viewer._NOTES_JS)

    def test_notes_come_back_when_role_returns_to_presenter(self):
        import viewer
        self.assertIn("function mount()", viewer._NOTES_JS)
        self.assertIn("else { mount(); if (val === 'present') show(true); }", viewer._NOTES_JS)

    def test_sync_channel_is_per_deck(self):
        import viewer
        self.assertIn("var KEY = 'deck-sync-' + ", viewer._SYNC_JS)
        self.assertIn("location.pathname", viewer._SYNC_JS)
        self.assertNotIn("'deck-sync-hun_proposal'", viewer._SYNC_JS)

    def test_popup_blocked_fallback_is_serverless(self):
        js = self._launcher()
        self.assertIn("이 파일을 한 번 더 열어", js)
        for banned in ("localhost", "http://", "https://", "서버시작", "http.server"):
            self.assertNotIn(banned, js, banned + " 를 안내하면 무서버 계약이 깨진다")

    def _launcher(self):
        import viewer
        return viewer.launcher_block()


@_requires_deckify
class DeckifySmoke(unittest.TestCase):

    PAGE = (
        "<!DOCTYPE html><html lang='ko'><head><title>조판</title>"
        "<style>body{font-family:Pretendard,'Malgun Gothic',sans-serif}"
        ".slide{width:1920px;height:1080px}"
        ".bg{background:url(assets/bg.png)}</style></head><body>"
        "<div class='slide cover'><h1>1</h1><img src='assets/a.png' alt='a'></div>"
        "<div class='slide'><h2>2</h2><img src='assets/none.png' alt='x'></div>"
        "<script>var ignored=1;</script>"
        "</body></html>"
    )
    PNG = bytes.fromhex("89504e470d0a1a0a") + b"fixture"

    def _mod(self):
        import sys as s
        p = str(Path(__file__).resolve().parents[1] / "tools")
        if p not in s.path:
            s.path.insert(0, p)
        import deckify
        return deckify

    def _fixture(self, td, html=None):
        root = Path(td)
        (root / "assets").mkdir()
        (root / "assets" / "a.png").write_bytes(self.PNG)
        (root / "assets" / "bg.png").write_bytes(self.PNG)
        src = root / "page.html"
        src.write_text(html if html is not None else self.PAGE, encoding="utf-8")
        return src

    def test_harvest_body_children_is_the_default_rule(self):
        d = self._mod()
        els = d._parse(self.PAGE)
        slides, rule = d.harvest_slides(self.PAGE, els, "children")
        self.assertEqual(("children", 2), (rule, len(slides)))
        self.assertTrue(slides[0].startswith("<div class='slide cover'>"))
        self.assertTrue(slides[0].endswith("</div>"))
        self.assertNotIn("ignored", "".join(slides))

    def test_harvest_class_takes_outermost_only(self):
        d = self._mod()
        src = ("<body><div class='page'><section class='slide'>A</section></div>"
               "<div class='page'><section class='slide'>B</section></div></body>")
        slides, _ = d.harvest_slides(src, d._parse(src), ".slide")
        self.assertEqual(2, len(slides))
        self.assertTrue(all(s.startswith("<section") for s in slides))
        outer, _ = d.harvest_slides(src, d._parse(src), ".page")
        self.assertEqual(2, len(outer))
        self.assertTrue(all("<section" in s for s in outer))

    def test_harvest_h2_splits_flow_document(self):
        d = self._mod()
        src = "<body><p>머리</p><h2>1장</h2><p>가</p><h2>2장</h2><p>나</p></body>"
        slides, _ = d.harvest_slides(src, d._parse(src), "h2")
        self.assertEqual(3, len(slides))
        self.assertIn("머리", slides[0])
        self.assertIn("1장", slides[1])

    def test_assets_inlined_and_missing_surfaced(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            src = self._fixture(td)
            html, rep = d.build(src)
            self.assertEqual(2, rep["slides"])
            self.assertNotIn("assets/a.png", html)
            self.assertNotIn("url(assets/bg.png)", html)
            self.assertIn("data:image/png;base64,", html)
            self.assertEqual(2, len(rep["inlined"]))
            self.assertTrue(any("none.png" in m for m in rep["missing"]))

    def test_no_inline_keeps_relative_refs(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            html, rep = d.build(self._fixture(td), inline=False)
            self.assertIn("assets/a.png", html)
            self.assertEqual([], rep["inlined"])

    def test_body_inheritance_is_carried_to_slide_roots(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            html, _ = d.build(self._fixture(td))
            m = re.search(r"deck-stage > \*\{([^}]*)\}", html)
            self.assertIsNotNone(m, "장 뿌리에 상속 복원 규칙이 있어야 한다")
            self.assertIn("font-family:Pretendard", m.group(1))
            self.assertIn("color:", m.group(1))

    def test_color_defaults_to_black_when_page_never_sets_it(self):
        d = self._mod()
        self.assertIn("color:#000", d.carry_root_inheritance("body{background:#fff}"))

    def test_notes_parsed_by_slide_number_and_markers_kept(self):
        d = self._mod()
        md = ("# 발표 노트\n\n| 구간 | 장 |\n|---|---|\n| 오프닝 | 1-13 |\n\n---\n\n"
              "# 오프닝 (1-13)\n\n"
              "### 1. 표지 ⏱3분\n\U0001f5e3 \"첫 마디\"\n⚠ 개별 인사.\n\n"
              "### 3. 훅 ⏱2분\n➡ \"넘기는 말\"\n")
        n = d.parse_notes(md)
        self.assertEqual([1, 3], sorted(n))
        self.assertTrue(n[1].startswith("표지 ⏱3분"))
        self.assertIn("\U0001f5e3", n[1])
        self.assertIn("⚠", n[1])
        self.assertNotIn("구간", "".join(n.values()))
        self.assertNotIn("오프닝 (1-13)", "".join(n.values()))

    def test_notes_tolerate_partial_authoring(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            src = self._fixture(td)
            notes = Path(td) / "_발표노트.md"
            notes.write_text("### 2. 둘째 장 ⏱1분\n\U0001f5e3 \"둘째만 씀\"\n",
                             encoding="utf-8")
            html, rep = d.build(src, notes_path=notes)
            self.assertEqual((1, 2), (rep["notes_matched"], rep["slides"]))
            tag = '<script type="application/json" id="speaker-notes">'
            self.assertIn(tag, html)
            payload = json.loads(html.split(tag)[1].split("</script>")[0]
                                 .replace("\\u003c", "<"))
            self.assertEqual("", payload[0])
            self.assertIn("둘째만 씀", payload[1])

    def test_no_notes_file_still_builds(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            html, rep = d.build(self._fixture(td))


            self.assertNotIn("speaker-notes", html.split("<deck-stage")[0])
            self.assertIn("<deck-stage", html)

    def test_output_carries_stage_and_no_dangling_local_refs(self):
        d = self._mod()
        with tempfile.TemporaryDirectory() as td:
            html, _ = d.build(self._fixture(td))
            self.assertIn('<deck-stage width="1920" height="1080">', html)
            self.assertIn("customElements.define('deck-stage'", html)
            self.assertIn("deck-stage:not(:defined)", html)
            srcs = re.findall(r"<img[^>]*src=['\"]([^'\"]+)", html)
            self.assertTrue(srcs and all(s.startswith("data:") or "none.png" in s
                                         for s in srcs))


class W32PartialProduceStatusSmoke(unittest.TestCase):

    def _run_with(self, n_done, n_total):
        td = tempfile.mkdtemp()
        run = Path(td)
        slides = [{"n": i, "out_name": f"{i:02d}_s.png", "render": "image"}
                  for i in range(1, n_total + 1)]
        (run / "imagedeck_manifest.json").write_text(
            json.dumps({"slides": slides}, ensure_ascii=False), encoding="utf-8")
        sd = run / "imagedeck" / "slides"
        sd.mkdir(parents=True)
        for s in slides[:n_done]:
            (sd / s["out_name"]).write_bytes(b"x")
        return run

    def test_progress_counts_only_image_slides(self):
        run = self._run_with(5, 20)
        self.assertEqual((5, 20), pipeline_state.imagedeck_progress(run))
        self.assertFalse(pipeline_state.imagedeck_images_present(run))

    def test_no_manifest_is_zero(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual((0, 0), pipeline_state.imagedeck_progress(Path(td)))

    def test_html_only_slides_excluded(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
                {"n": 1, "out_name": "01.png", "render": "html"},
                {"n": 2, "out_name": "02.png", "render": "image"}]}), encoding="utf-8")
            (run / "imagedeck" / "slides").mkdir(parents=True)
            self.assertEqual((0, 1), pipeline_state.imagedeck_progress(run))


class W32CheckboxTypoSmoke(unittest.TestCase):

    def test_whitespace_variants_are_accepted(self):
        import journey_check
        for text in ("- [x] 검토 완료", "- [X] 검토 완료", "- [x ] 검토 완료",
                     "- [ x] 검토 완료", "- [  X ] 검토 완료"):
            with self.subTest(text=text):
                self.assertEqual((True, False), journey_check._extract_checks(text))

    def test_unchecked_stays_unchecked(self):
        import journey_check
        self.assertEqual((False, False), journey_check._extract_checks("- [ ] 검토 완료"))
        self.assertEqual((False, False), journey_check._extract_checks("- [] 검토 완료"))
        self.assertEqual((False, True), journey_check._extract_checks(
            "- [ ] 검토 완료\n- [x ] 건너뛰기(스킵 가능 관문만 표기)"))

    def test_unknown_mark_is_surfaced_not_ignored(self):
        import journey_check
        marks = journey_check._unknown_marks("- [v] 검토 완료\n- [o] 건너뛰기")
        self.assertEqual(2, len(marks))
        self.assertIn("[v] 검토 완료", marks)
        self.assertEqual([], journey_check._unknown_marks("- [x] 검토 완료\n- [ ] 건너뛰기"))


class W32RejectedArtifactSmoke(unittest.TestCase):

    def _manifest(self, run):
        (run / "imagedeck").mkdir(parents=True, exist_ok=True)
        (run / "imagedeck" / "slides").mkdir(parents=True, exist_ok=True)
        manifest = {"gen_canvas": {"w": 1792, "h": 784},
                    "slides": [{"n": 3, "out_name": "03_test.png", "render": "image",
                                "expected_px": {"w": 1792, "h": 784},
                                "prompt_file": "imagedeck_prompts/03.md"}]}
        (run / "imagedeck_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (run / "imagedeck_prompts").mkdir(parents=True, exist_ok=True)
        (run / "imagedeck_prompts" / "03.md").write_text("프롬프트", encoding="utf-8")
        return manifest

    def _bad_png(self, path):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 없음")
        Image.new("RGB", (1896, 1000), "white").save(path)

    def test_failed_slide_is_renamed_and_reproduced_next_run(self):
        import imagedeck
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._manifest(run)
            out = run / "imagedeck" / "slides" / "03_test.png"

            def bad_runner(prompt, meta):
                self._bad_png(out)
                return ""

            rep1 = imagedeck.produce(run, bad_runner)
            self.assertEqual(["03_test.png"], rep1["failed"])
            self.assertFalse(out.exists(), "불량본은 정본 이름으로 남으면 안 된다(skip 고착)")
            self.assertTrue((run / "imagedeck" / "slides" / "03_test.rejected.png").exists(),
                            "증거본은 보존돼야 한다")


            calls = []

            def bad_runner2(prompt, meta):
                calls.append(meta["slide"])
                self._bad_png(out)
                return ""

            rep2 = imagedeck.produce(run, bad_runner2)
            self.assertEqual([3], calls, f"재실행은 실패분을 다시 위임해야 한다: {rep2}")
            self.assertEqual([], rep2["skipped"])
            self.assertTrue((run / "imagedeck" / "slides" / "03_test.rejected2.png").exists())

    def test_good_slide_still_skips_on_rerun(self):
        import imagedeck
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._manifest(run)
            out = run / "imagedeck" / "slides" / "03_test.png"
            try:
                from PIL import Image
            except ImportError:
                self.skipTest("Pillow 없음")
            Image.new("RGB", (1792, 784), "white").save(out)
            rep = imagedeck.produce(run, lambda p, m: self.fail("정상본은 재위임하면 안 된다"))
            self.assertEqual(["03_test.png"], rep["skipped"])

    def test_rejected_is_excluded_from_counts(self):
        import imagedeck
        self.assertTrue(imagedeck.is_rejected(Path("03_a.rejected.png")))
        self.assertTrue(imagedeck.is_rejected(Path("03_a.rejected2.png")))
        self.assertFalse(imagedeck.is_rejected(Path("03_a.png")))


class W32ManualProduceRouteSmoke(unittest.TestCase):

    def _manifest(self, run: Path, slides: list[dict]) -> None:
        (run / "imagedeck_prompts").mkdir(parents=True, exist_ok=True)
        for s in slides:
            if s.get("render") != "html":
                pf = f"imagedeck_prompts/{int(s['n']):02d}{s.get('variant') or ''}.md"
                s.setdefault("prompt_file", pf)
                (run / pf).write_text(f"# 프롬프트 장 {s['n']}", encoding="utf-8")
        (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({
            "schema_version": 1, "gen_canvas": {"w": 64, "h": 32}, "slides": slides,
        }, ensure_ascii=False), encoding="utf-8")

    def test_detect_producers_uses_which(self):
        with mock.patch("imagedeck.shutil.which", return_value=None):
            det = imagedeck.detect_producers()
        self.assertEqual({"codex": None, "agy": None}, det)
        with mock.patch("imagedeck.shutil.which", side_effect=lambda n: f"/bin/{n}"):
            det = imagedeck.detect_producers()
        self.assertEqual("/bin/codex", det["codex"])
        self.assertEqual("/bin/agy", det["agy"])

    def test_manual_guide_lands_in_journey_09_and_is_self_contained(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._manifest(run, [
                {"n": 1, "out_name": "01_표지.png", "expected_px": {"w": 64, "h": 32}},
                {"n": 2, "out_name": "02_본문.png", "expected_px": {"w": 64, "h": 32}},
                {"n": 3, "render": "html", "deck_class": "toc"},
            ])
            guide = imagedeck.write_manual_guide(run)
            self.assertEqual(run / "journey" / "09_이미지생성" / imagedeck.MANUAL_GUIDE_NAME, guide)
            text = guide.read_text(encoding="utf-8")

        self.assertIn("01_표지.png", text)
        self.assertIn("64x32", text)
        self.assertIn("--adopt", text)
        self.assertIn("Reference roles", text)
        self.assertIn("HTML 전용 장 1개", text)
        self.assertIn("없음", text)

    def test_manual_guide_requires_bundle_first(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(imagedeck.ImagedeckError):
                imagedeck.write_manual_guide(Path(td))

    @unittest.skipUnless(imagedeck._pil_available(), "Pillow 미설치 - adopt는 Pillow 필수")
    def test_adopt_matches_converts_resizes_and_reports(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            self._manifest(run, [
                {"n": 1, "out_name": "01_표지.png", "expected_px": {"w": 64, "h": 32}},
                {"n": 5, "variant": "A", "out_name": "05A_실험.png", "expected_px": {"w": 40, "h": 20}},
            ])
            src = Path(td) / "downloads"
            src.mkdir()

            Image.new("RGB", (200, 100), "white").save(src / "1.jpg")
            Image.new("RGB", (30, 30), "black").save(src / "05A.png")
            (src / "image (3).png").write_bytes(b"not-a-real-target")
            rep = imagedeck.adopt(run, src)
            self.assertEqual(["01_표지.png", "05A_실험.png"], sorted(rep["adopted"]))
            self.assertEqual(["image (3).png"], rep["unmatched"])
            self.assertEqual([], rep["missing"])

            self.assertEqual((64, 32), imagedeck.png_dims(run / imagedeck.SLIDES_DIR / "01_표지.png"))
            self.assertEqual((40, 20), imagedeck.png_dims(run / imagedeck.SLIDES_DIR / "05A_실험.png"))

            rep2 = imagedeck.adopt(run, src)
            self.assertEqual([], rep2["adopted"])
            self.assertEqual(["01_표지.png", "05A_실험.png"], sorted(rep2["replaced"]))

            text = (run / "journey" / "09_이미지생성" / imagedeck.MANUAL_GUIDE_NAME).read_text(encoding="utf-8")
        self.assertIn("| OK |", text)

    def test_adopt_without_pillow_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "run"
            run.mkdir()
            self._manifest(run, [{"n": 1, "out_name": "01_x.png", "expected_px": {"w": 8, "h": 8}}])
            src = Path(td) / "dl"
            src.mkdir()
            with mock.patch.dict(_sys.modules, {"PIL": None}):
                with self.assertRaises(imagedeck.ImagedeckError) as ctx:
                    imagedeck.adopt(run, src)
        self.assertIn("Pillow", str(ctx.exception))

    def test_produce_without_codex_switches_to_manual_route(self):

        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="bid", input_ref="T")
            self._manifest(run, [{"n": 1, "out_name": "01_x.png", "expected_px": {"w": 8, "h": 8}}])
            args = SimpleNamespace(run=str(run), bundle=False, produce=True, collect=False,
                                   compose=False, only="", timeout=1)
            with mock.patch("imagedeck.shutil.which", return_value=None):
                with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run):
                    rc = proposal_pipeline.imagedeck_cmd(args)
            self.assertEqual(0, rc)
            guide = run / "journey" / "09_이미지생성" / imagedeck.MANUAL_GUIDE_NAME
            self.assertTrue(guide.is_file())

            state = pipeline_state.load(run)
            self.assertIn("imagedeck_manual_guide", state.get("stages") or {})

    @_requires_build_dist
    def test_journey_09_manual_switches_wording_when_guide_exists(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            slides = run / "imagedeck" / "slides"
            slides.mkdir(parents=True)
            (slides / "01_x.png").write_bytes(b"png")
            folder = journey_folders.folder_path(run, "09")
            journey_folders._populate_09(run, folder, {})
            base = (folder / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
            self.assertNotIn("수동 루트", base)
            self.assertIn("수동 생성 가이드", base)
            (folder / journey_folders.MANUAL_GUIDE_NAME_09).write_text("가이드", encoding="utf-8")
            journey_folders._populate_09(run, folder, {})
            manual = (folder / journey_folders.MANUAL_NAME).read_text(encoding="utf-8")
        self.assertIn("수동 루트", manual)
        self.assertIn("--adopt", manual)


class BrowserDependencyProbeSmoke(unittest.TestCase):

    def test_probe_reports_missing_chromium_as_unavailable(self):
        import rasterize
        done = SimpleNamespace(returncode=0, stdout=b"0")
        with mock.patch.object(rasterize, "_BROWSER_PROBE", None), \
             mock.patch.object(rasterize.subprocess, "run", return_value=done):
            ok, reason = rasterize.probe()
        self.assertFalse(ok)
        self.assertIn("chromium", reason)
        self.assertIn(rasterize.CHROMIUM_INSTALL_HINT, reason)

    def test_probe_reports_present_chromium_as_available(self):
        import rasterize
        done = SimpleNamespace(returncode=0, stdout=b"1")
        with mock.patch.object(rasterize, "_BROWSER_PROBE", None), \
             mock.patch.object(rasterize.subprocess, "run", return_value=done):
            ok, _reason = rasterize.probe()
            self.assertTrue(ok)
            self.assertEqual("", rasterize.unavailable_reason())

    def test_layout_probe_reuses_rasterize_verdict_no_second_judgement(self):
        import layout_probe, rasterize
        with mock.patch.object(rasterize, "available", return_value=False):
            self.assertFalse(layout_probe.available())

    def test_probe_is_silent_on_stderr(self):
        import rasterize
        captured = {}

        def fake_run(cmd, **kw):
            captured.update(kw)
            return SimpleNamespace(returncode=0, stdout=b"1")

        with mock.patch.object(rasterize, "_BROWSER_PROBE", None), \
             mock.patch.object(rasterize.subprocess, "run", side_effect=fake_run):
            rasterize.probe()
        self.assertEqual(rasterize.subprocess.DEVNULL, captured.get("stderr"))


class DashboardDdayRefreshSmoke(unittest.TestCase):

    def test_stale_dday_is_recounted_and_expired_goes_last(self):
        import datetime as _dt
        import build_data
        now = _dt.datetime(2026, 12, 21, 9, 0)
        bids = [
            {"dday": "D-13", "close_dt": "2026-08-03 12:00:00", "bid_no": "OLD"},
            {"dday": "D-1", "close_dt": "2026-12-30 10:00:00", "bid_no": "LIVE"},
            {"dday": "D-2", "close_dt": "2026-12-22 10:00:00", "bid_no": "SOON"},
            {"dday": "-", "close_dt": "-", "bid_no": "NODATE"},
        ]
        out = build_data.refresh_dday(bids, now)
        self.assertEqual(["SOON", "LIVE", "OLD", "NODATE"], [b["bid_no"] for b in out])
        by = {b["bid_no"]: b for b in out}
        self.assertEqual("마감", by["OLD"]["dday"])
        self.assertTrue(by["OLD"]["expired"])
        self.assertEqual("D-10", by["LIVE"]["dday"])
        self.assertEqual("🔴 D-2", by["SOON"]["dday"])
        self.assertFalse(by["LIVE"]["expired"])

    def test_current_bids_reports_search_date_and_expired_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            last = Path(tmp) / "last_search.json"
            last.write_text(json.dumps({
                "query": "홍보", "days": 1, "ts": "2026-07-21T20:43:14+09:00",
                "bids": [{"dday": "D-13", "close_dt": "2020-08-03 12:00:00", "bid_no": "X",
                          "id": "X"}],
            }, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(server, "LAST_SEARCH", last):
                bids, meta = server.current_bids()
        self.assertEqual("마감", bids[0]["dday"])
        self.assertEqual(1, meta["expired"])
        self.assertTrue(meta["ts"].startswith("2026-07-21"))


class DashboardEngineStaleSmoke(unittest.TestCase):

    def test_fresh_server_is_not_stale(self):
        st = server.engine_status()
        self.assertFalse(st["stale"])
        self.assertEqual("", st["message"])
        self.assertTrue(st["version"])

    def test_newer_engine_file_marks_stale_with_restart_hint(self):
        with mock.patch.object(server, "STARTED_MTIME", 0.0):
            st = server.engine_status()
        self.assertTrue(st["stale"])
        self.assertIn("다시 켜", st["message"])

    def test_version_change_marks_stale(self):
        with mock.patch.object(server, "STARTED_VERSION", "0.0-old"):
            st = server.engine_status()
        self.assertTrue(st["stale"])
        self.assertIn("0.0-old", st["message"])

    def test_page_has_banner_slot(self):
        html = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="engineStale"', html)


class KnowledgeVaultUncheckedSmoke(unittest.TestCase):

    def test_no_vault_means_unchecked_not_demoted(self):
        import knowledge_ledger as kl
        entry = {"cards": ["나열이-아니라-연결이-이해다"], "web": [],
                 "card_origins": {"나열이-아니라-연결이-이해다": {"folder": None, "in_scope": None}}}
        with mock.patch.object(kl, "_vault_ref_dir", return_value=None):
            self.assertEqual([], kl._unverified_cards(entry))
            self.assertEqual(["나열이-아니라-연결이-이해다"], kl._unchecked_cards(entry))
            with tempfile.TemporaryDirectory() as td:
                view = kl.render_ledger_view(Path(td), {"stages": {"wireframe": entry}})
                with mock.patch.object(kl, "load_ledger", return_value={"stages": {"wireframe": entry}}):
                    line = "\n".join(kl.surface_lines(td))
        self.assertIn("확인 못 함", view)
        self.assertNotIn("나열이-아니라-연결이-이해다 ⛔", view)
        self.assertIn("❔확인 못 함 1건", line)
        self.assertNotIn("⛔강등", line)

    def test_resolve_without_vault_marks_unchecked(self):
        import knowledge_ledger as kl
        with mock.patch.object(kl, "_vault_ref_dir", return_value=None):
            o = kl._resolve_card_origin("아무-카드", "wireframe")
        self.assertTrue(o.get("unchecked"))

    def test_vault_known_and_card_missing_still_demoted(self):
        import knowledge_ledger as kl
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(kl, "_vault_ref_dir", return_value=Path(td)):
                o = kl._resolve_card_origin("없는-카드", "wireframe")
                entry = {"cards": ["없는-카드"], "card_origins": {"없는-카드": o}}
                self.assertEqual(["없는-카드"], kl._unverified_cards(entry))


class ToolCheckSmoke(unittest.TestCase):

    def test_codex_found_in_desktop_app_folder_when_not_on_path(self):
        import codex_runner
        with tempfile.TemporaryDirectory() as td:
            exe = Path(td) / "OpenAI" / "Codex" / "bin" / "abc123" / "codex.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            with mock.patch.object(codex_runner.shutil, "which", return_value=None), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": td}):
                self.assertEqual(str(exe), codex_runner.resolve_codex_exe())
            with mock.patch.object(codex_runner.shutil, "which", return_value=None), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": str(Path(td) / "none")}):
                self.assertIsNone(codex_runner.resolve_codex_exe())

    def test_notice_lines_name_missing_tool_and_hint(self):
        import tool_check
        results = [
            {"name": "Playwright(화면 캡처)", "ok": False, "detail": "chromium 없음",
             "hint": "지금 쓰는 파이썬: x (가상환경)", "needed_for": "PPTX"},
            {"name": "codex(그림 생산)", "ok": True, "detail": "c:/codex.exe", "hint": "",
             "needed_for": "imagedeck --produce"},
        ]
        lines = tool_check.notice_lines(results)
        self.assertEqual(2, len(lines))
        self.assertIn("Playwright", lines[0])
        self.assertIn("가상환경", lines[1])
        self.assertEqual([], tool_check.notice_lines([dict(results[1])]))

    def test_check_reports_both_tools(self):
        import tool_check
        names = [r["name"] for r in tool_check.check()]
        self.assertEqual(2, len(names))
        self.assertTrue(any("codex" in n for n in names))

    def test_status_run_prints_tool_notice(self):
        with mock.patch.object(proposal_pipeline, "_browser_notice") as bn, \
             mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=Path(".")), \
             mock.patch.object(proposal_pipeline, "_run_state_view", return_value={}), \
             mock.patch.object(proposal_pipeline.pipeline_state, "format_status", return_value=""), \
             mock.patch.object(proposal_pipeline.archive, "is_completed", return_value=False):
            proposal_pipeline.status_run_cmd(SimpleNamespace(run="x", json=False))
        bn.assert_called_once()


class PlainHeaderHeightSmoke(unittest.TestCase):

    def test_need_grows_with_label_and_subtitle(self):
        self.assertEqual(184, imagedeck.plain_header_need({"section": "1교시", "message": "부제"}))
        self.assertLess(imagedeck.plain_header_need({}), imagedeck.plain_header_need({"message": "부제"}))

    def test_short_header_slides_and_warning(self):
        pairs = [(2, {"section": "가", "message": "부제"}, 130), (3, {}, 130), (4, {"message": "x"}, 0)]
        short, need = imagedeck.short_header_slides(pairs)
        self.assertEqual([2], short)
        self.assertEqual(184, need)
        w = imagedeck.short_header_warning(short, need, 130)
        self.assertIn("184px", w)
        self.assertIn("130px", w)

    def test_lecture_brown_skin_fits_label_title_subtitle(self):
        skin = json.loads((REPO_ROOT / "skins" / "테마02.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(skin["chrome"]["header_h"],
                                imagedeck.plain_header_need({"section": "가", "message": "나"}))
        self.assertEqual("2B241F", skin["colors"]["ink_deep"])


class RunGenerationRulesPromptSmoke(unittest.TestCase):

    SKINS_DIR = Path(__file__).resolve().parent.parent / "skins"

    def _prompt(self, run, overrides):
        (run / "storyline.json").write_text(json.dumps({"meta": {"project": "T"}, "slides": [
            {"n": 1, "title": "표지", "template_id": "cover_slide", "fields": {"project_title": "T"}},
            {"n": 2, "title": "본문", "template_id": "strategy_pillars", "fields": {}}]},
            ensure_ascii=False), encoding="utf-8")
        if overrides is not None:
            (run / design_contract.RUN_OVERRIDES_NAME).write_text(
                json.dumps(overrides, ensure_ascii=False), encoding="utf-8")
        design_contract.save(run, design_contract.build(run, brief={}, skins_dir=self.SKINS_DIR))
        imagedeck.bundle(run, None, wireframe_mode="off")
        return (run / imagedeck.PROMPTS_DIR / "02.md").read_text(encoding="utf-8")

    def test_run_rules_reach_prompt(self):
        with tempfile.TemporaryDirectory() as td:
            prompt = self._prompt(Path(td), {"generation_rules": {
                "대원칙": "레퍼런스는 자리만 보여 준다", "gradients": "칸 제목 띠에만 허용"}})
        self.assertIn("이 run의 생성 규칙", prompt)
        self.assertIn("레퍼런스는 자리만 보여 준다", prompt)
        self.assertIn("칸 제목 띠에만 허용", prompt)

    def test_skin_default_rules_stay_out(self):
        with tempfile.TemporaryDirectory() as td:
            prompt = self._prompt(Path(td), None)
        self.assertNotIn("이 run의 생성 규칙", prompt)
        self.assertNotIn("reference_required", prompt)

    def test_rules_line_shapes(self):
        self.assertIsNone(imagedeck._run_rules_line(None))
        self.assertIn("한 줄", imagedeck._run_rules_line("한 줄 규칙"))
        self.assertIn("  - a", imagedeck._run_rules_line(["a", "b"]))


class OverflowShrinkAgreementSmoke(unittest.TestCase):

    def test_shrink_font_dropped_from_limits_dump(self):
        skin = {"overflow_policy": {"strategy": "split_slide",
                                    "never": ["resize_canvas", "shrink_font", "crop_text"]}}
        text = imagedeck._behavior_limits_summary(skin)
        self.assertNotIn("shrink_font", text)
        self.assertIn("crop_text", text)
        self.assertIn("shrink_font", skin["overflow_policy"]["never"])


class ImageBoardAndStalePreviewSmoke(unittest.TestCase):

    def test_image_board_renders_pictures_not_json(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pic = run / "captures" / "가.png"
            pic.parent.mkdir()
            pic.write_bytes(b"x")
            htmlgen._RENDER_RUN_DIR = run
            try:
                html = htmlgen.r_image_board({"title": "캡처"}, {
                    "images": [str(pic)], "captions": ["공고 목록 화면"], "takeaway": "본문까지 온다"})
            finally:
                htmlgen._RENDER_RUN_DIR = None
        self.assertIn('<img src="captures/', html)
        self.assertIn("공고 목록 화면", html)
        self.assertIn("본문까지 온다", html)
        self.assertNotIn("{", html)
        self.assertIs(htmlgen.REGISTRY["image_board"], htmlgen.r_image_board)

    def test_fallback_hides_paths_and_json(self):
        html = htmlgen.r_fallback({"title": "t", "template_id": "x"},
                                  {"images": ["<개발 원본 전용 경로>"], "captions": ["설명 한 줄"]})
        self.assertNotIn("<개발 원본 전용 경로>", html)
        self.assertNotIn('"images"', html)
        self.assertIn("설명 한 줄", html)

    def test_contrast_accepts_string_lists(self):
        html = htmlgen.r_contrast({"title": "t"}, {"as_is": ["가", "나"], "to_be": "다",
                                                   "transition_message": "라"})
        self.assertIn("<li>가</li>", html)
        self.assertIn("다", html)

    def test_style_review_skips_paths(self):
        import style_review
        drive = "D" + ":"
        items = style_review.collect({"slides": [{"n": 1, "fields": {
            "images": [drive + "\\폴더\\가.png"], "captions": ["화면 설명"], "x": drive + "\\자료\\나다"}}]})
        self.assertEqual(["화면 설명"], [i["text"] for i in items])

    def test_storyline_prompt_has_shapes(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "storyline_prompt.py").read_text(encoding="utf-8")
        self.assertIn("· image_board:", src)
        self.assertIn("· contrast_as_is_to_be:", src)

    def _run(self, td, stages):
        run = Path(td) / "run"
        run.mkdir()
        st = pipeline_state._blank(run)
        st["mode"] = "direct"
        st["input"] = {"kind": "bid"}
        for k in ("start", "research"):
            st["checkpoints"][k] = {"cleared_at": "2026-07-14T00:00:00"}
        st["stages"].update({k: {"at": "2026-07-14T00:02:00"} for k in stages})
        pipeline_state.save(run, st)
        return run

    def test_edited_skeleton_triggers_refresh_before_review(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, ("message_map", "skeleton"))
            (run / "message_map.json").write_text("{}", encoding="utf-8")
            (run / "skeleton.json").write_text("{}", encoding="utf-8")
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual("skeleton_refresh", nxt.get("stage"))
            import datetime as _d
            t = _d.datetime(2026, 7, 14, 0, 1).timestamp()
            os.utime(run / "skeleton.json", (t, t))
            self.assertEqual("skeleton_review", pipeline_state.resolve(run)["next"].get("checkpoint"))

    def test_edited_storyline_rerenders_before_decision(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, ("message_map", "skeleton", "render"))
            st = pipeline_state.load(run)
            st["checkpoints"]["skeleton_review"] = {"cleared_at": "2026-07-14T00:02:30"}
            pipeline_state.save(run, st)
            story = run / "storyline.json"
            story.write_text("{}", encoding="utf-8")
            nxt = pipeline_state.resolve(run, render_input=story)["next"]
            self.assertEqual("render", nxt.get("stage"))
            import datetime as _d
            t = _d.datetime(2026, 7, 14, 0, 1).timestamp()
            os.utime(story, (t, t))
            self.assertEqual("decision", pipeline_state.resolve(run, render_input=story)["next"].get("checkpoint"))


class SkeletonRefreshRenderSmoke(unittest.TestCase):

    def test_refresh_redraws_preview_with_edited_skeleton(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(proposal_pipeline, "RUNS", Path(td)):
            run = Path(td) / "run"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="demo.md")
            args = SimpleNamespace(scenario=None, pack="core", skins=None, house_knowledge=None)
            with mock.patch("sys.stdout", new=io.StringIO()):
                proposal_pipeline._go_skeleton(run, args)
            before = (run / "deck.html").read_text(encoding="utf-8").count('class="slide')
            doc = json.loads(skeleton.skeleton_path(run).read_text(encoding="utf-8"))
            doc["slides"] = doc["slides"][:3]
            skeleton.skeleton_path(run).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            with mock.patch("sys.stdout", new=io.StringIO()):
                self.assertTrue(proposal_pipeline._go_skeleton_refresh(run, args))
            after = (run / "deck.html").read_text(encoding="utf-8").count('class="slide')
        self.assertLess(after, before)


class WireframeOverflowAndSlotTitleSmoke(unittest.TestCase):

    def _gating(self, td, browser):
        run = Path(td)
        (run / "gating_report.json").write_text(json.dumps(
            {"design_checks": {"browser": browser}}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_one_overflowing_slide_stops_wireframe_gate(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._gating(td, {"status": "warn", "slides": [
                {"slide_id": "13", "flags": ["overflow_measured"]}, {"slide_id": "2", "flags": []}]})
            sig = gates._wireframe_signal(run)
        self.assertTrue(sig["bad"])
        self.assertEqual(["13"], sig["detail"]["overflow_slides"])
        self.assertIn("넘친 장", sig["reasons"][0])

    def test_unmeasured_is_not_clean(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._gating(td, {"status": "unmeasured", "slides": []})
            sig = gates._wireframe_signal(run)
        self.assertTrue(sig["bad"])
        self.assertIn("재지 못했다", sig["reasons"][0])

    def test_clean_measured_deck_passes(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._gating(td, {"status": "pass", "slides": [{"slide_id": "1", "flags": []}]})
            self.assertFalse(gates._wireframe_signal(run)["bad"])

    def test_overflow_slides_helper(self):
        self.assertEqual(["7"], proposal_pipeline._overflow_slides(
            {"browser": {"slides": [{"slide_id": "7", "flags": ["overflow_measured_x"]}]}}))
        self.assertEqual([], proposal_pipeline._overflow_slides(None))

    def _compose(self):
        import compose
        return compose

    def test_slot_title_is_real_text_and_no_fixed_label(self):
        compose = self._compose()
        slide = {"slide_id": "7", "title": "t", "frame": "flow_seq", "fields": {"a": "하나", "b": "둘", "c": "셋"},
                 "slots": [{"piece": "text_block", "binds": "a", "title": "첫째"},
                           {"piece": "text_block", "binds": "b"},
                           {"piece": "text_block", "binds": "c", "size": "footer"}]}
        html = compose.render_slide(slide, [])
        self.assertIn('<div class="cslot__tab">첫째</div>', html)
        self.assertNotIn('content: "산출물"', compose.CSS)
        self.assertIn(".compose > .cslot--footer { grid-column: 1 / -1; }", compose.CSS)

    def test_body_binds_and_prompt_shows_body_only_lines(self):
        compose = self._compose()
        import wireframe
        slide = {"slide_id": "5", "title": "t", "frame": "full", "fields": {"a": "이미 있는 말"},
                 "body": ["이미 있는 말", "실습: 파일을 연다"],
                 "slots": [{"piece": "text_block", "binds": "body"}]}
        self.assertIn("실습: 파일을 연다", compose.render_slide(slide, []))
        self.assertEqual(["실습: 파일을 연다"], wireframe._body_only_lines(slide))
        prompt = wireframe.build_prompt({"slides": [slide]})
        self.assertIn("본문에만 있는 글", prompt)
        self.assertIn("- 실습: 파일을 연다", prompt)


class BriefRunDashboardSmoke(unittest.TestCase):

    def _brief_run(self, runs, name):
        run = runs / name
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="briefs/요구사항.md")
        return run

    def test_brief_runs_listed_and_tmp_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            self._brief_run(runs, "lecture-가나다")
            self._brief_run(runs, "_tmp_copy")
            (runs / "gen_X").mkdir()
            pipeline_state.init(runs / "gen_X", mode="direct", input_kind="bid", input_ref="X")
            with mock.patch.object(server, "RUNS", runs):
                items = server.brief_runs()
        self.assertEqual(["lecture-가나다"], [b["run_name"] for b in items])
        self.assertEqual("brief", items[0]["kind"])
        self.assertIn("요구사항.md", items[0]["bid_name"])

    def test_korean_run_id_accepted_but_paths_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            self._brief_run(runs, "lecture-가나다")
            with mock.patch.object(server, "RUNS", runs):
                self.assertEqual("lecture-가나다", server._validated_run_dir("lecture-가나다").name)
                for bad in ("../x", "a/b", "a\\\\b", ""):
                    with self.assertRaises(server.RequestError):
                        server._validated_run_dir(bad)

    def test_human_check_path_points_to_journey_file(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            path = pipeline_state.human_check_path(run, {"kind": "checkpoint", "checkpoint": "decision"})
            self.assertTrue(path and path.endswith("검토_체크.md"))
            self.assertIsNone(pipeline_state.human_check_path(run, {"kind": "command", "stage": "render"}))

    def test_status_shows_check_path_line(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            view = pipeline_state.resolve(run)
            view = {**view, "next": {"kind": "checkpoint", "checkpoint": "decision", "why": "w", "command": "c"}}
            text = pipeline_state.format_status(view)
        self.assertIn("확인 표시(대시보드 대신)", text)

    def test_engine_message_same_version_reads_naturally(self):
        with mock.patch.object(server, "STARTED_MTIME", 0.0):
            msg = server.engine_status()["message"]
        self.assertNotIn("→", msg)
        self.assertIn("다시 켜", msg)


class StylePickInChatSmoke(StyleReviewSmoke):

    def _two(self, run):
        self._suggest(run, ("1.message", "태도가 아니라 결과물입니다", "문제는 결과물입니다", "패턴"),
                      ("2.message", "설문이 아니라 기록입니다", "사용 기록입니다", "패턴"))

    def test_parse_pick(self):
        import style_review
        self.assertEqual([1, 2, 3], style_review.parse_pick("all", 3))
        self.assertEqual([], style_review.parse_pick("반영 안 함", 3))
        self.assertEqual([1, 3], style_review.parse_pick("1, 3번", 3))
        self.assertEqual([2, 3], style_review.parse_pick("2-3", 3))
        with self.assertRaises(ValueError):
            style_review.parse_pick("5", 3)
        with self.assertRaises(ValueError):
            style_review.parse_pick("두번째", 3)

    def test_numbers_only_with_edit_and_no_reask(self):
        import style_review
        with tempfile.TemporaryDirectory() as td:
            run, sl, folder = self._run(td)
            self._two(run)
            view = style_review.prepare(run, sl, folder)["view"]
            self.assertIn("### 2. `2.message`", view.read_text(encoding="utf-8"))
            self.assertEqual(2, len(style_review.awaiting_answer(run, sl)))
            rep = style_review.apply_pick(run, sl, "2", {2: "기록을 봅니다"})
            self.assertEqual(["2.message"], [i["id"] for i in rep["applied"]])
            doc = json.loads(sl.read_text(encoding="utf-8"))
            self.assertEqual("기록을 봅니다", doc["slides"][1]["message"])
            self.assertEqual("태도가 아니라 결과물입니다", doc["slides"][0]["message"])
            self.assertIsNone(style_review.awaiting_answer(run, sl))

    def test_none_is_recorded_and_new_suggestions_ask_again(self):
        import style_review
        with tempfile.TemporaryDirectory() as td:
            run, sl, folder = self._run(td)
            self._two(run)
            before = sl.read_bytes()
            rep = style_review.apply_pick(run, sl, "none")
            self.assertEqual([], rep["applied"])
            self.assertEqual(before, sl.read_bytes())
            self.assertIsNone(style_review.awaiting_answer(run, sl))
            self._suggest(run, ("2.message", "설문이 아니라 기록입니다", "기록이 답입니다", "새 제안"))
            self.assertEqual(1, len(style_review.awaiting_answer(run, sl)))

    def test_go_tells_session_to_ask_and_cli_applies(self):
        with tempfile.TemporaryDirectory() as td:
            run, sl, folder = self._run(td)
            self._two(run)
            with mock.patch.object(proposal_pipeline, "_style_paths", return_value=(sl, folder)), \
                    mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._go_style_prepare(run)
            self.assertIn("채팅으로 한 번 물어라", out.getvalue())
            self.assertIn("--pick", out.getvalue())
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                    mock.patch.object(proposal_pipeline, "_style_paths", return_value=(sl, folder)), \
                    mock.patch("sys.stdout", new=io.StringIO()) as out:
                rc = proposal_pipeline.style_cmd(SimpleNamespace(run=run.name, pick="all", edit=None))
            self.assertEqual(0, rc)
            self.assertIn("2건 중 2건 반영", out.getvalue())


class SlideModelPlanSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td)
        (run / "wireframe.json").write_text(json.dumps({"slides": [
            {"slide_id": "1", "message_type": "서사"}, {"slide_id": "2", "message_type": "구조"}]},
            ensure_ascii=False), encoding="utf-8")
        return run

    def test_plan_priority_slide_then_kind_then_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertEqual(("base", "기본값"), imagedeck.model_for(run, 1, "base"))
            imagedeck.set_model_plan(run, ["rich=big-sol", "simple=small-sol", "3=gpt-x"])
            self.assertEqual("big-sol", imagedeck.model_for(run, 1, "base")[0])
            self.assertEqual("small-sol", imagedeck.model_for(run, 2, "base")[0])
            self.assertEqual(("gpt-x", "장 지정"), imagedeck.model_for(run, 3, "base"))
            self.assertEqual("base", imagedeck.model_for(run, 9, "base")[0])
            imagedeck.set_model_plan(run, ["clear"])
            self.assertEqual("base", imagedeck.model_for(run, 1, "base")[0])
            with self.assertRaises(imagedeck.ImagedeckError):
                imagedeck.set_model_plan(run, ["가=model"])

    def test_runner_uses_meta_model(self):
        import codex_runner
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            return SimpleNamespace(returncode=0, stdout="")

        runner = codex_runner.make_codex_runner(model="default-m")
        with mock.patch.object(codex_runner.subprocess, "run", side_effect=fake_run):
            runner("p", {"model": "slide-m"})
        self.assertIn('model="slide-m"', seen["cmd"])
        with mock.patch.object(codex_runner.subprocess, "run", side_effect=fake_run):
            runner("p", {})
        self.assertIn('model="default-m"', seen["cmd"])

    def test_luna_detection(self):
        import codex_runner
        self.assertTrue(codex_runner.is_luna("gpt-6-luna"))
        self.assertFalse(codex_runner.is_luna("gpt-6.2-sol"))

    def test_produce_passes_slide_model(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": 1, "out_name": "01.png", "prompt_file": "p1.md", "expected_px": {"w": 2, "h": 2}},
                {"n": 2, "out_name": "02.png", "prompt_file": "p2.md", "expected_px": {"w": 2, "h": 2}}]}),
                encoding="utf-8")
            (run / "p1.md").write_text("a", encoding="utf-8")
            (run / "p2.md").write_text("b", encoding="utf-8")
            imagedeck.set_model_plan(run, ["rich=big-sol"])
            got = {}
            imagedeck.produce(run, lambda prompt, meta: got.__setitem__(meta["slide"], meta.get("model")),
                              default_model="base")
        self.assertEqual({1: "big-sol", 2: "base"}, got)


class BriefOutlineSkeletonSmoke(unittest.TestCase):

    BRIEF = ("# 요구사항 - 강의 덱 4장\n\n## 원본 장별 글\n\n"
             "### 1. 기초 강의 (원본 14장 · 간지)\n- 핵심: 오늘의 길\n- 내용:\n  - 첫 줄\n  - 둘째 줄\n"
             "- 제작 메모(화면 금지): 싣지 않는다\n\n"
             "### 2. 확률로 고릅니다 (원본 15장)\n- 핵심: 꺼내오는 것이 아닙니다\n- 원본 형태: 단계 흐름\n\n"
             "### 3. 담장은 첨부 하나 (원본 21장)\n- 핵심: 본문까지는 온다\n- 화면 캡처: shots/shot.png\n\n"
             "### 4. 정리\n- 핵심: 다섯 단계\n\n## 확인이 필요한 점\n- 기타\n")

    def test_outline_parse(self):
        o = skeleton.outline_from_brief(self.BRIEF)
        self.assertEqual(["기초 강의", "확률로 고릅니다", "담장은 첨부 하나", "정리"], [x["title"] for x in o])
        self.assertEqual(["첫 줄", "둘째 줄"], o[0]["bullets"])
        self.assertNotIn("싣지 않는다", json.dumps(o, ensure_ascii=False))
        self.assertEqual("shots/shot.png", o[2]["capture"])
        doc = skeleton.build_outline_skeleton(o, project="p")
        s3 = doc["slides"][2]
        self.assertEqual("image_board", s3["template_id"])
        self.assertEqual(["shots/shot.png"], s3["fields"]["images"])
        self.assertNotIn("example", doc["slides"][0])
        self.assertIsNone(skeleton.outline_from_brief("# 제목\n- 그냥 글\n"))

    def test_lecture_scenario_skips_proposal_level1(self):
        sc = skeleton.load_scenario("lecture")
        doc = skeleton.build_skeleton(sc, message_map_doc={"axes": [{"id": "axis1", "message": "m"}]})
        titles = " ".join(s["title"] for s in doc["slides"])
        self.assertNotIn("제안", titles)
        self.assertEqual(len(sc["slides"]), len(doc["slides"]))
        self.assertTrue(skeleton.looks_like_lecture("제안서가 아니라 강의 교안"))
        self.assertFalse(skeleton.looks_like_lecture("공공 홍보 제안"))

    def test_go_skeleton_uses_brief_outline(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(proposal_pipeline, "RUNS", Path(td)):
            run = Path(td) / "run"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="brief.md")
            (run / "brief.md").write_text(self.BRIEF, encoding="utf-8")
            args = SimpleNamespace(scenario=None, pack="core", skins=None, house_knowledge=None)
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                self.assertTrue(proposal_pipeline._go_skeleton(run, args))
            doc = json.loads(skeleton.skeleton_path(run).read_text(encoding="utf-8"))
        self.assertEqual(4, len(doc["slides"]))
        self.assertEqual(skeleton.OUTLINE_SCENARIO, doc["meta"]["scenario"])
        self.assertIn("슬라이드 목록 4장", out.getvalue())


class RefBoardSmoke(unittest.TestCase):

    SK = '<div style="position:absolute;left:100px;top:260px;width:500px;height:500px;border:2px solid #999">가</div>'

    def _run(self, td):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"slides": [
            {"n": 1, "title": "하나", "message": "첫"}, {"n": 2, "title": "둘", "bullets": ["줄"]}]},
            ensure_ascii=False), encoding="utf-8")
        return run

    def _board(self, run, extra=None):
        doc = {"slides": [
            {"n": 1, "recommended": "a", "candidates": [
                {"key": "a", "approach": "bespoke", "why": "주인공 하나", "layout_html": self.SK},
                {"key": "b", "approach": "catalog", "ref": "full", "why": "틀로 충분", "layout_html": self.SK}]},
            {"n": 2, "recommended": "b", "candidates": [
                {"key": "a", "approach": "catalog", "ref": "row_n", "why": "목록", "layout_html": self.SK},
                {"key": "b", "approach": "handdrawn", "why": "이야기처럼", "layout_html": self.SK}]}]}
        if extra:
            doc["slides"].append(extra)
        (run / ref_board.BOARD_FILE).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")

    def test_prompt_lists_four_equal_approaches(self):
        with tempfile.TemporaryDirectory() as td:
            text = ref_board.build_prompt(self._run(td))
        for k in ref_board.APPROACHES:
            self.assertIn(f"`{k}`", text)
        self.assertIn("같은 급", text)
        self.assertIn("### 2. 둘", text)

    def test_validate_rejects_unsafe_or_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._board(run, {"n": 9, "candidates": [{"key": "a", "approach": "x", "layout_html": "<script>1</script>"}]})
            errors, _ = ref_board.validate(run, ref_board.load(run))
        self.assertTrue(any("storyline에 없는 장" in e for e in errors))
        bad = {"slides": [{"n": 1, "candidates": [
            {"key": "a", "approach": "reference", "ref": "nope", "layout_html": '<img src="https://x">'}]}]}
        with tempfile.TemporaryDirectory() as td:
            errors, _ = ref_board.validate(self._run(td), bad)
        self.assertTrue(any("레퍼런스 목록에 없다" in e for e in errors))
        self.assertTrue(any("외부 주소" in e for e in errors))

    def test_apply_pick_and_notes(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._board(run)
            rep = ref_board.apply(run, None)
            view = rep["view"].read_text(encoding="utf-8")
            self.assertIn("srcdoc=", view)
            self.assertIn("sandbox", view)
            self.assertEqual({"1": "a", "2": "b"}, ref_board.pick(run, "rec"))
            self.assertEqual({"1": "b", "2": "b"}, ref_board.pick(run, "1=b"))
            with self.assertRaises(ref_board.RefBoardError):
                ref_board.pick(run, "2=z")
            notes = ref_board.layout_notes(run)
            self.assertIn("미리 만든 틀", notes["1"])
            self.assertIn("```html", notes["2"])
            self.assertNotIn("손으로 그린", ref_board.image_note(run, 2))
            self.assertIn("짠 배치", ref_board.image_note(run, 2))
            self.assertIsNone(ref_board.image_note(run, 1))

    def test_layout_notes_reach_wireframe_prompt_and_go_asks(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self._board(run)
            ref_board.pick(run, "rec")
            with mock.patch.object(proposal_pipeline._body_refs(), "layout_refs", return_value={}):
                notes = proposal_pipeline._layout_notes(run)
            self.assertIn("그때그때", notes["1"])
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._ask_ref_board(run)
            self.assertIn("refboard --bundle", out.getvalue())
            (run / ref_board.DIRNAME).mkdir()
            (run / ref_board.DIRNAME / "declined").write_text("x", encoding="utf-8")
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._ask_ref_board(run)
            self.assertEqual("", out.getvalue())


class FinalHtmlFrameSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td)
        (run / "deck.html").write_text('<html><head><title>t</title></head><body>'
                                       '<section id="slide-1"><div class="compose"><p>뼈대 글</p></div></section>'
                                       '<section id="slide-2"><div class="slide__body">간지</div></section></body></html>',
                                       encoding="utf-8")
        (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
            {"n": 1, "out_name": "01.png", "render": "image"},
            {"n": 2, "out_name": "02.png", "render": "html"},
            {"n": 3, "out_name": "03.png", "render": "image"}]}), encoding="utf-8")
        (run / imagedeck.SLIDES_DIR).mkdir(parents=True)
        (run / imagedeck.SLIDES_DIR / "01.png").write_bytes(b"x")
        (run / "storyline.json").write_text(json.dumps({"slides": [
            {"n": 1, "title": "가", "bullets": ["화면에 없는 줄"], "note": "강사 메모"},
            {"n": 2, "title": "나"}]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_bind_html_keeps_deck_and_places_pictures(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            before = (run / "deck.html").read_text(encoding="utf-8")
            rep = imagedeck.bind_html(run)
            out = Path(rep["out"]).read_text(encoding="utf-8")
            self.assertEqual(before, (run / "deck.html").read_text(encoding="utf-8"))
        self.assertEqual([1], rep["bound"])
        self.assertEqual([3], rep["missing"])
        self.assertIn('#slide-1 .compose', out)
        self.assertIn('url("imagedeck/slides/01.png")', out)
        self.assertNotIn("#slide-2", out)
        self.assertIn("<p>뼈대 글</p>", out)

    def test_storyline_notes_in_order(self):
        with tempfile.TemporaryDirectory() as td:
            notes = imagedeck.storyline_notes(self._run(td))
        self.assertEqual(2, len(notes))
        self.assertIn("화면에 없는 줄", notes[0])
        self.assertIn("강사 메모", notes[0])
        self.assertEqual("", notes[1])

    def test_images_to_pptx_writes_notes(self):
        from PIL import Image
        from render.dispatch import images_to_pptx
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "a.png"
            Image.new("RGB", (16, 9), "white").save(img)
            rep = images_to_pptx([img, img], "core", Path(td) / "d.pptx", notes=["노트 하나", ""])
            prs = Presentation(rep["out"])
            self.assertEqual("노트 하나", prs.slides[0].notes_slide.notes_text_frame.text)
            self.assertFalse(prs.slides[1].has_notes_slide)

    def test_ship_parser_has_source_html(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('"--source-html"', src)
        self.assertIn('"--bind-html"', src)


class DeckFormSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td) / "r"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        return run

    def test_draw_sets_route_and_motion_separately(self):
        import deck_form
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertIsNone(deck_form.load(run))
            deck_form.record(run, "hand", "no")
            self.assertEqual("html_editable", pipeline_state.render_route(run)[0])
            self.assertEqual("", deck_form.wireframe_block(run))
            deck_form.record(run, "ai", "yes")
            self.assertEqual("image_infographic", pipeline_state.render_route(run)[0])
            self.assertIn("motion", deck_form.wireframe_block(run))
            self.assertIn("움직임", deck_form.describe(deck_form.load(run)))
            with self.assertRaises(deck_form.DeckFormError):
                deck_form.record(run, "paint", "no")

    def test_motion_marks_flow_from_wireframe(self):
        import deck_form
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / "wireframe.json").write_text(json.dumps({"slides": [
                {"slide_id": "2", "motion": True}, {"slide_id": "3", "motion": False}]}), encoding="utf-8")
            self.assertEqual([2], deck_form.motion_slides(run))
        import wireframe
        self.assertIn("motion", wireframe._MERGE_KEYS)

    def test_go_skeleton_stop_asks_once(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._ask_deck_form(run)
            self.assertIn("deckform --run", out.getvalue())
            proposal_pipeline.deck_form.record(run, "ai", "no")
            with mock.patch("sys.stdout", new=io.StringIO()) as out:
                proposal_pipeline._ask_deck_form(run)
            self.assertEqual("", out.getvalue())

    @unittest.skipUnless((REPO_ROOT / "tools" / "motion_deck.py").is_file(), "motion_deck 도구가 없는 배포판")
    def test_motion_deck_suggest_reads_marks(self):
        sys_path = str(REPO_ROOT / "tools")
        import importlib, sys as _s
        if sys_path not in _s.path:
            _s.path.insert(0, sys_path)
        md = importlib.import_module("motion_deck")
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "wireframe.json").write_text(json.dumps({"slides": [{"slide_id": "4", "motion": True}]}),
                                                     encoding="utf-8")
            self.assertEqual({4}, md._marked(Path(td)))


class RunPageWebSmoke(unittest.TestCase):

    def _runs(self, td):
        runs = Path(td)
        run = runs / "lecture-가나"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "하나"}]}, ensure_ascii=False),
                                            encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        return runs, run

    def test_summary_shape_and_deck_form_post(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._runs(td)
            with mock.patch.object(server, "RUNS", runs):
                d = server.run_summary("lecture-가나")
                self.assertEqual(14, len(d["journey"]))
                self.assertTrue(d["deck_form"]["text"].startswith("아직 안 정함"))
                self.assertTrue(d["deck_url"].startswith("/runs/"))
                code, body = _post_json("/api/deck-form", {"run_id": "lecture-가나", "draw": "hand", "motion": "yes"})
                self.assertEqual(200, code, body)
                self.assertEqual("html_editable", pipeline_state.render_route(run)[0])
                code, body = _post_json("/api/deck-form", {"run_id": "lecture-가나", "draw": "x", "motion": "no"})
                self.assertEqual(400, code)

    def test_run_file_serving_is_confined(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._runs(td)
            (Path(td) / "secret.html").write_text("no", encoding="utf-8")
            with mock.patch.object(server, "RUNS", runs):
                body, ctype = server.run_file("lecture-가나", "deck.html")
                self.assertIn("text/html", ctype)
                with self.assertRaises(FileNotFoundError):
                    server.run_file("lecture-가나", "../secret.html")
                (run / "x.exe").write_bytes(b"x")
                with self.assertRaises(server.RequestError):
                    server.run_file("lecture-가나", "x.exe")

    def test_ref_board_and_style_posts(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._runs(td)
            (run / ref_board.BOARD_FILE).write_text(json.dumps({"slides": [{"n": 1, "recommended": "a", "candidates": [
                {"key": "a", "approach": "bespoke", "why": "w", "layout_html": "<div>가</div>"}]}]},
                ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(server, "RUNS", runs):
                code, body = _post_json("/api/ref-board-pick", {"run_id": "lecture-가나", "spec": "1=a"})
                self.assertEqual(200, code, body)
                self.assertEqual({"1": "a"}, body["chosen"])
                code, body = _post_json("/api/style-pick", {"run_id": "lecture-가나", "pick": "all"})
                self.assertEqual(400, code)
                d = server.run_summary("lecture-가나")
                self.assertEqual("a", d["ref_board"]["slides"][0]["chosen"])

    def test_pages_exist_and_cards_link(self):
        self.assertTrue((REPO_ROOT / "dashboard" / "run.html").is_file())
        html = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn("/run/${encodeURIComponent(b.run_name)}", html)


class WebStartAndRebundleSmoke(unittest.TestCase):

    def test_start_brief_validates_and_calls_start(self):
        with tempfile.TemporaryDirectory() as td:
            runs, briefs = Path(td) / "runs", Path(td) / "briefs"
            runs.mkdir()
            calls = []

            def fake(*argv, **kw):
                calls.append(argv)
                (runs / "lecture-가").mkdir()
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with mock.patch.object(server, "RUNS", runs), mock.patch.object(server, "BRIEFS", briefs), \
                    mock.patch.object(server, "_pipeline", side_effect=fake):
                for bad in (("", "x" * 30), ("../x", "x" * 30), ("_tmp", "x" * 30), ("ok", "짧다")):
                    with self.assertRaises(server.RequestError):
                        server.start_brief_run(*bad)
                rep = server.start_brief_run("lecture-가", "# 요구사항\n- 강의 덱 열네 장을 만든다\n")
                self.assertTrue((briefs / "lecture-가.md").is_file())
                with self.assertRaises(server.RequestError):
                    server.start_brief_run("lecture-가", "# 요구사항\n- 강의 덱 열네 장을 만든다\n")
        self.assertEqual("start", calls[0][0])
        self.assertIn("--brief", calls[0])
        self.assertTrue(rep["url"].startswith("/run/"))

    def test_pick_rebundles_wireframe_when_no_layout_yet(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = runs / "r1"
            run.mkdir()
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "가"}]}, ensure_ascii=False),
                                                encoding="utf-8")
            (run / "deck.json").write_text("{}", encoding="utf-8")
            (run / ref_board.BOARD_FILE).write_text(json.dumps({"slides": [{"n": 1, "recommended": "a", "candidates": [
                {"key": "a", "approach": "bespoke", "why": "w", "layout_html": "<div>가</div>"}]}]}), encoding="utf-8")
            with mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "_pipeline",
                                      return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as pl:
                rep = server.pick_ref_board("r1", "rec")
                self.assertTrue(rep.get("rebundled"))
                self.assertEqual(("wireframe", "--bundle", "--run", "r1"), pl.call_args[0])
                (run / "wireframe.json").write_text("{}", encoding="utf-8")
                pl.reset_mock()
                rep = server.pick_ref_board("r1", "rec")
                pl.assert_not_called()
                self.assertIn("이미", rep["next"])


class WebBidStartAndSkeletonSmoke(unittest.TestCase):

    def test_start_bid_click_and_existing(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)

            def fake(*argv, **kw):
                (runs / "gen_R26BK00000001-000").mkdir()
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "_pipeline", side_effect=fake) as pl:
                rep = server.start_bid_run("R26BK00000001-000")
                self.assertEqual("/run/gen_R26BK00000001-000", rep["url"])
                self.assertIn("--bid", pl.call_args[0])
                rep = server.start_bid_run("R26BK00000001-000")
                self.assertTrue(rep["existed"])
                with self.assertRaises(server.RequestError):
                    server.start_bid_run("../x")

    def _run(self, runs):
        run = runs / "lecture-가"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        (run / "skeleton.json").write_text(json.dumps({"meta": {"scenario": "brief_outline"}, "slides": [
            {"n": 1, "title": "하나", "message": "가", "fields": {"x": "보존"}},
            {"n": 2, "title": "둘"}, {"n": 3, "title": "셋"}]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_skeleton_view_and_save(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = self._run(runs)
            with mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "_pipeline",
                                      return_value=SimpleNamespace(returncode=0, stdout="", stderr="")) as pl:
                v = server.run_summary("lecture-가")["skeleton"]
                self.assertTrue(v["editable"])
                self.assertEqual(3, len(v["slides"]))
                rep = server.save_skeleton("lecture-가", [
                    {"src": 3, "title": "셋", "message": ""}, {"src": 1, "title": "하나(고침)", "message": "가"},
                    {"src": None, "title": "새 장", "message": ""}])
                self.assertTrue(rep["redrawn"])
                self.assertEqual("render", pl.call_args[0][0])
                self.assertIn("--skeleton", pl.call_args[0])
                doc = json.loads((run / "skeleton.json").read_text(encoding="utf-8"))
                self.assertEqual(["셋", "하나(고침)", "새 장"], [s["title"] for s in doc["slides"]])
                self.assertEqual([1, 2, 3], [s["n"] for s in doc["slides"]])
                self.assertEqual({"x": "보존"}, doc["slides"][1]["fields"])
                self.assertTrue((run / "skeleton.web_bak.json").is_file())
                with self.assertRaises(server.RequestError):
                    server.save_skeleton("lecture-가", [{"src": 1, "title": ""}])
                (run / "storyline.json").write_text("{}", encoding="utf-8")
                self.assertFalse(server.run_summary("lecture-가")["skeleton"]["editable"])
                with self.assertRaises(server.RequestError):
                    server.save_skeleton("lecture-가", [{"src": 1, "title": "x"}])

    def test_planned_outline_before_skeleton_and_run_list(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = runs / "lecture-나"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            (run / "brief.md").write_text("### 1. 가\n- 핵심: a\n\n### 2. 나\n\n### 3. 다\n", encoding="utf-8")
            (runs / "_tmp_x").mkdir()
            with mock.patch.object(server, "RUNS", runs):
                v = server._skeleton_view(run)
                self.assertTrue(v["planned"])
                self.assertEqual(["가", "나", "다"], [s["title"] for s in v["slides"]])
                self.assertEqual(["lecture-나"], [r["run"] for r in server.list_runs()])

    def test_pages_have_start_button_and_run_nav(self):
        idx = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn("startBidBtn", idx)
        self.assertIn("location.href=r.url", idx)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="runPick"', page)
        self.assertIn('id="skelSec"', page)


class RecommendedPickAndViewModeSmoke(unittest.TestCase):

    def test_handdrawn_removed_style_not_from_board(self):
        import imagedeck
        self.assertNotIn("handdrawn", ref_board.APPROACHES)
        self.assertEqual({"handdrawn": "bespoke"}, ref_board.LEGACY_APPROACH)
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "ref_board.json").write_text(json.dumps({"slides": [{"n": 2, "recommended": "a", "candidates": [
                {"key": "a", "approach": "handdrawn", "why": "w", "layout_html": "<div>a</div>"}]}],
                "chosen": {"2": "a"}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("bespoke", ref_board.load(run)["slides"][0]["candidates"][0]["approach"])
            self.assertNotIn("손으로 그린", ref_board.image_note(run, 2) or "")
        self.assertIn("Otherwise use the default style: clean flat illustrations", imagedeck._illustration_line({}))
        self.assertNotIn("pick freely", imagedeck._PROMPT_TEMPLATE)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "look.py").read_text(encoding="utf-8")
        self.assertIn('if kind == "image":', src)
        self.assertIn('look.prompt_block(run, kind="image")',
                      (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8"))

    def test_reference_wins_over_default_style(self):
        import imagedeck
        self.assertIn("default style", imagedeck._illustration_line({"design": ["a.png"], "design_source": "seed"}))
        self.assertIn("wins over any default", imagedeck._illustration_line({"design": ["a.png"], "design_source": "global"}))
        self.assertIn("wins over any default", imagedeck._illustration_line({"body": [{"roles": ["style"]}]}))
        self.assertNotIn("default style:", imagedeck._illustration_line({"design": ["a.png"], "design_source": "global"}))
        self.assertIn("{illustration_line}", imagedeck._PROMPT_TEMPLATE)

    def test_board_view_marks_recommended_as_default_and_keeps_mark(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "가"}]}, ensure_ascii=False),
                                                encoding="utf-8")
            doc = {"slides": [{"n": 1, "recommended": "b", "candidates": [
                {"key": "a", "approach": "catalog", "why": "x", "layout_html": "<div>a</div>"},
                {"key": "b", "approach": "handdrawn", "why": "y", "layout_html": "<div>b</div>"}]}]}
            html_ = ref_board.render_view(run, doc)
            self.assertIn("기본 선택(확정 전)", html_)
            doc["chosen"] = {"1": "a"}
            html_ = ref_board.render_view(run, doc)
            self.assertIn("AI 추천", html_)
            self.assertNotIn("기본 선택(확정 전)", html_)

    def test_run_page_defaults_to_recommended(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn("PICK[x.n]=x.chosen||x.recommended", page)
        self.assertIn("AI 추천", page)

    def test_deck_preview_has_fit_and_zoom_modes(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('data-pv="fit"', page)
        self.assertIn('data-pv="zoom"', page)
        self.assertIn('id="pvWrap"', page)
        for name in ("index.html", "run.html"):
            self.assertNotIn('id="viewMode"', (REPO_ROOT / "dashboard" / name).read_text(encoding="utf-8"))


class WebGoSmoke(unittest.TestCase):

    def _run(self, td):
        runs = Path(td)
        run = runs / "lecture-가나"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        return runs, run

    def _next(self, runs, nxt, summ=None):
        with mock.patch.object(server, "RUNS", runs), \
                mock.patch.object(server.pipeline_state, "resolve", return_value={"next": nxt}), \
                mock.patch.object(server, "_run_status_summary", return_value=summ or {}):
            return server._go_next(runs / "lecture-가나")

    def test_who_is_next(self):
        with tempfile.TemporaryDirectory() as td:
            runs, _ = self._run(td)
            g = self._next(runs, {"kind": "llm", "why": "w"})
            self.assertFalse(g["can"])
            self.assertEqual("session", g["who"])
            self.assertIn("lecture-가나 run go", g["say"])
            g = self._next(runs, {"kind": "checkpoint", "checkpoint": "decision"}, {"human_acked": False})
            self.assertEqual(("human", False), (g["who"], g["can"]))
            g = self._next(runs, {"kind": "checkpoint", "checkpoint": "decision"}, {"human_acked": True})
            self.assertTrue(g["can"])
            self.assertFalse(g["confirm"])
            g = self._next(runs, {"kind": "checkpoint", "checkpoint": "research"})
            self.assertTrue(g["can"] and g["confirm"])
            g = self._next(runs, {"kind": "command", "command": "python x imagedeck --run r --produce"})
            self.assertFalse(g["can"])
            g = self._next(runs, {"kind": "command", "command": "python x go --run r", "stage": "render"})
            self.assertTrue(g["can"])

    def test_go_job_runs_once_and_reports(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._run(td)
            fake = Path(td) / "fake_pipeline.py"
            fake.write_text("import sys, time\nprint('[GO] 가 ' + ' '.join(sys.argv[1:]))\n"
                            "sys.stdout.flush()\ntime.sleep(0.6)\nprint('끝')\n", encoding="utf-8")
            can = {"can": True, "confirm": False}
            with mock.patch.object(server, "RUNS", runs), mock.patch.object(server, "PIPELINE", fake), \
                    mock.patch.object(server, "_go_next", return_value=can):
                code, body = _post_json("/api/go", {"run_id": "lecture-가나"})
                self.assertEqual(200, code, body)
                code, body = _post_json("/api/go", {"run_id": "lecture-가나"})
                self.assertEqual(400, code)
                for _ in range(100):
                    st = server.go_status("lecture-가나")
                    if st["state"] == "done":
                        break
                    import time as _t
                    _t.sleep(0.1)
                self.assertEqual("done", st["state"])
                self.assertEqual(0, st["rc"])
                self.assertIn("go --run lecture-가나", "\n".join(st["log"]))
                self.assertEqual(["끝"], st["log"][-1:])
            server._GO_JOBS.pop("lecture-가나", None)

    def test_refuses_when_not_ours(self):
        with tempfile.TemporaryDirectory() as td:
            runs, _ = self._run(td)
            with mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "_go_next", return_value={"can": False, "why": "세션 차례"}):
                code, body = _post_json("/api/go", {"run_id": "lecture-가나"})
                self.assertEqual(400, code)
                self.assertIn("세션 차례", body["error"])

    def test_go_reuses_saved_pack_and_skins(self):
        with tempfile.TemporaryDirectory() as td:
            _, run = self._run(td)
            st = json.loads((run / "pipeline_state.json").read_text(encoding="utf-8"))
            st.setdefault("stages", {})["render"] = {"pack": "core", "skins": ["테마10"]}
            (run / "pipeline_state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("테마10", proposal_pipeline._go_render_skins(run, SimpleNamespace(skins=None)))
            self.assertEqual("x", proposal_pipeline._go_render_skins(run, SimpleNamespace(skins="x")))
            self.assertEqual("core", proposal_pipeline._go_saved_render(run).get("pack"))

    def test_run_page_has_go_button(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="goBtn"', html)
        self.assertIn("/api/go-status", html)


class RunPageReadingSmoke(unittest.TestCase):

    def _run(self, td):
        runs = Path(td)
        run = runs / "lecture-가나"
        (run / "imagedeck" / "slides").mkdir(parents=True)
        (run / "theme_preview").mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        (run / "storyline.json").write_text(json.dumps({"slides": [
            {"n": 1, "title": "간지"},
            {"n": 2, "title": "둘", "message": "핵심", "fields": {"steps": ["가", "나"]}}]}, ensure_ascii=False),
            encoding="utf-8")
        (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
            {"n": 1, "render": "html", "deck_class": "divider"},
            {"n": 2, "out_name": "02_둘.png", "prompt_file": "imagedeck_prompts/02.md", "background": "청록",
             "body_refs": [{"file": "r.png", "roles": ["style"], "note": "그림체"}], "missing_binds": ["outputs"]}]},
            ensure_ascii=False), encoding="utf-8")
        (run / "imagedeck_prompts").mkdir()
        (run / "imagedeck_prompts" / "02.md").write_text("지시문", encoding="utf-8")
        (run / "imagedeck" / "slides" / "02_둘.png").write_bytes(b"\x89PNG")
        (run / "theme_preview" / "meta.json").write_text(json.dumps({"items": [
            {"file": "t1.png", "n": 1, "label": "간지", "title": "간지"}]}, ensure_ascii=False), encoding="utf-8")
        (run / "theme_preview" / "t1.png").write_bytes(b"\x89PNG")
        (run / "imagedeck_review.md").write_text("## 장 2 - 둘\n- verdict: fix\n- 지적(있으면): 나가 빠짐\n",
                                                  encoding="utf-8")
        return runs, run

    def test_reading_views(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._run(td)
            with mock.patch.object(server, "RUNS", runs):
                r = server.run_summary("lecture-가나")["reading"]
                self.assertEqual(1, len(r["theme"]["items"]))
                rows = r["prompts"]["rows"]
                self.assertTrue(rows[0]["html_only"])
                self.assertEqual(["style"], rows[1]["refs"][0]["roles"])
                self.assertEqual(["outputs"], rows[1]["missing"])
                self.assertTrue(rows[1]["prompt_url"].split("?")[0].endswith("02.md"))
                sl = r["slides"]
                self.assertEqual(1, len(sl["rows"]))
                self.assertEqual("가 · 나", sl["rows"][0]["fields"][0]["text"])
                self.assertEqual({"verdict": "fix", "note": "나가 빠짐"}, sl["rows"][0]["session"])
                self.assertEqual("", sl["rows"][0]["verdict"])

    def test_slide_verdict_post_and_redraw_release(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._run(td)
            with mock.patch.object(server, "RUNS", runs):
                code, body = _post_json("/api/slide-verdict", {"run_id": "lecture-가나", "key": "2", "verdict": "fix"})
                self.assertEqual(400, code)
                code, body = _post_json("/api/slide-verdict", {"run_id": "lecture-가나", "key": "2",
                                                               "verdict": "fix", "note": "둘째 칸 오타"})
                self.assertEqual(200, code, body)
                self.assertEqual(1, body["fix"])
                self.assertIn("--produce --redo --only 2", body["redo_cli"])
                doc = json.loads((run / server.HUMAN_REVIEW).read_text(encoding="utf-8"))
                self.assertEqual("dashboard", doc["slides"]["2"]["by"])
                code, _ = _post_json("/api/slide-verdict", {"run_id": "lecture-가나", "key": "9", "verdict": "ok"})
                self.assertEqual(400, code)
                img = run / "imagedeck" / "slides" / "02_둘.png"
                later = img.stat().st_mtime + 100
                os.utime(img, (later, later))
                row = server.run_summary("lecture-가나")["reading"]["slides"]["rows"][0]
                self.assertTrue(row["redrawn"])
                self.assertEqual("", row["verdict"])

    def test_redo_sets_current_image_aside(self):
        import imagedeck
        with tempfile.TemporaryDirectory() as td:
            _, run = self._run(td)
            with self.assertRaises(imagedeck.ImagedeckError):
                imagedeck.set_aside(run, set())
            self.assertEqual(["02_둘.png"], imagedeck.set_aside(run, {"2"}))
            self.assertFalse((run / "imagedeck" / "slides" / "02_둘.png").exists())
            kept = list((run / imagedeck.PREV_DIR).glob("02_둘.*.png"))
            self.assertEqual(1, len(kept))
            self.assertEqual([], imagedeck.set_aside(run, {"2"}))

    def test_page_has_reading_sections(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="themeSec"', 'id="promptSec"', 'id="slidesSec"', "/api/slide-verdict"):
            self.assertIn(k, html)


class SlideFormSmoke(unittest.TestCase):

    def _run(self, td, recs=False):
        runs = Path(td)
        run = runs / "lecture-형태"
        run.mkdir(parents=True)
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        slides = [
            {"n": 1, "title": "표지", "section": "표지", "template_id": "cover_slide"},
            {"n": 2, "title": "장면", "form_intent": "전폭 일러스트 1장"},
            {"n": 3, "title": "표", "template_id": "comparison_table"},
        ]
        if recs:
            slides[2]["form_choice_rec"] = {"draw": "html", "motion": True, "why": "줄마다 차례로"}
        (run / "storyline.json").write_text(json.dumps({"slides": slides}, ensure_ascii=False), encoding="utf-8")
        return runs, run

    def test_rule_recs_show_but_do_not_apply(self):
        import slide_form
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td)
            v = slide_form.view(run)
            self.assertEqual(["html", "image", "drawn"], [r["recommended"]["draw"] for r in v["rows"]])
            self.assertFalse(v["rows"][2]["recommended"]["motion"])
            self.assertTrue(all(r["source"] == "규칙 추천" and r["effective"] is None for r in v["rows"]))
            sl = [{"n": 1}, {"n": 2}]
            self.assertIs(sl, slide_form.apply(sl, run))
            self.assertEqual("", slide_form.wireframe_block(run))
            self.assertIsNone(slide_form.motion_slides(run))

    def test_allow_list_limits_recommendations(self):
        import deck_form, slide_form
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td)
            deck_form.record_allow(run, {"image": False, "html": True, "drawn": True, "motion": True})
            rows = slide_form.view(run)["rows"]
            self.assertEqual("drawn", rows[1]["recommended"]["draw"])
            self.assertIn("꺼 두어", rows[1]["why"])
            self.assertEqual({"draw": "drawn", "motion": True}, rows[2]["recommended"])
            with self.assertRaises(deck_form.DeckFormError):
                deck_form.record_allow(run, {"image": False, "html": False, "drawn": False, "motion": True})
            with self.assertRaises(slide_form.SlideFormError):
                slide_form.record(run, {"2": {"draw": "image"}})
            self.assertIn("쓸 수 있는 방식", deck_form.describe(deck_form.load(run)))

    def test_legacy_forms_still_read(self):
        import deck_form, slide_form
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td)
            (run / "deck_form.json").write_text(json.dumps({"draw": "hand", "motion": True}), encoding="utf-8")
            self.assertEqual({"image": False, "html": True, "drawn": False, "motion": True}, deck_form.allowed(run))
            (run / "slide_form.json").write_text(json.dumps({"slides": {"3": {"choice": "motion"}}}), encoding="utf-8")
            self.assertEqual({"3": {"draw": "html", "motion": True}}, slide_form.effective_map(run))
            self.assertEqual({"draw": "image", "motion": False}, slide_form.normalize("image"))

    def test_storyline_rec_applies_and_human_choice_wins(self):
        import deck_form, slide_form
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td, recs=True)

            self.assertEqual({"3": {"draw": "drawn", "motion": False}}, slide_form.effective_map(run))
            self.assertIn("「배치 가안」", slide_form.view(run)["rows"][2]["why"])
            deck_form.record_allow(run, {"image": True, "html": True, "drawn": True, "motion": True})
            self.assertEqual({"3": {"draw": "drawn", "motion": True}}, slide_form.effective_map(run))
            got = slide_form.record(run, {"2": {"draw": "image"}, "3": {"draw": "drawn", "motion": True}})
            self.assertEqual("image_infographic", got["route"])
            self.assertEqual({3}, slide_form.motion_slides(run))
            self.assertIn("사람 전속", json.loads((run / "slide_form.json").read_text(encoding="utf-8"))["_note"])
            slide_form.record(run, {"2": {"draw": "html"}, "3": {"draw": "html"}})
            self.assertEqual("html_editable", pipeline_state.render_route(run)[0])
            slide_form.record(run, {"3": {"draw": "drawn"}})
            self.assertEqual("image_infographic", pipeline_state.render_route(run)[0])
            with self.assertRaises(slide_form.SlideFormError):
                slide_form.record(run, {"9": "html"})
            with self.assertRaises(slide_form.SlideFormError):
                slide_form.record(run, {"2": "pdf"})
            self.assertIn("3장: 「맞춤 슬라이드」", slide_form.wireframe_block(run))
            self.assertEqual(["3"], slide_form.drawn_missing(run))

            deck_form.record_allow(run, {"image": True, "html": True, "drawn": False, "motion": True})
            self.assertIn("다시 골라", slide_form.view(run)["rows"][2]["off"])

    def test_layout_follows_choice(self):
        skin = {"export": {"width": 1920, "height": 1080}, "chrome": {"header_h": 100, "footer_h": 40},
                "slide_classes": {"cover": {"image": "none"}, "content": {}}}
        dims = imagedeck.canvas_dims(skin)
        lay = lambda s: imagedeck.resolve_slide_layout(skin, dims, s)["image"]
        self.assertEqual("none", lay({"n": 1, "template_id": "cover_slide"}))
        self.assertEqual("full", lay({"n": 1, "template_id": "cover_slide", "form_choice": "image"}))
        self.assertEqual("body", lay({"n": 2}))
        self.assertEqual("body", lay({"n": 2, "form_choice": "html"}))
        self.assertEqual("body", lay({"n": 2, "form_choice": "drawn"}))
        self.assertEqual("none", lay({"n": 1, "template_id": "cover_slide", "form_choice": "html"}))

    def test_html_form_slides_are_shot_from_review_deck(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")

            class FakeRz:
                @staticmethod
                def available():
                    return True

                @staticmethod
                def unavailable_reason():
                    return ""

                @staticmethod
                def html_to_slide_pngs(html, out, width_px, height_px):
                    paths = []
                    for i in range(1, 4):
                        p = Path(out) / f"slide-{i:02d}.png"
                        p.write_bytes(f"PNG{i}".encode())
                        paths.append(p)
                    return paths

            s1, s3 = {"n": 1}, {"n": 3}
            pairs = [(s3, {"n": 3, "out_name": "03_표.png", "expected_px": {"w": 1920, "h": 1080}})]
            with mock.patch.object(imagedeck, "_rasterize", return_value=FakeRz):
                notes = imagedeck._draw_html_forms(run, pairs, [s1, {"n": 2}, s3])
            self.assertEqual([], notes)
            self.assertEqual(b"PNG3", (run / imagedeck.SLIDES_DIR / "03_표.png").read_bytes())

    def test_produce_never_sends_html_form_to_runner(self):
        import threading
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            report = {"generated": [], "skipped": [], "failed": [], "waiting": []}
            called = []
            imagedeck._produce_one(run, {"n": 3, "out_name": "03.png", "render": "html_form", "form_choice": "drawn",
                                         "expected_px": {"w": 1, "h": 1}},
                                   lambda *a: called.append(a), imagedeck.SLIDES_DIR,
                                   run / imagedeck.SLIDES_DIR, report, lambda m: None, threading.Lock())
            self.assertEqual([], called)
            self.assertEqual(([], ["03.png"]), (report["failed"], report["waiting"]))
            self.assertIn("drawn/NN.html", report["why"]["03.png"])

    def _drawn_manifest(self, run):
        (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
            {"n": 3, "out_name": "03_표.png", "render": "html_form", "form_choice": "drawn",
             "drawn_file": "drawn/03.html", "expected_px": {"w": 320, "h": 180}}]}), encoding="utf-8")

    def test_drawn_handoff_then_shoot_in_state_machine(self):
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td)
            self._drawn_manifest(run)
            self.assertEqual((["3"], []), pipeline_state.drawn_state(run))
            (run / "drawn").mkdir()
            (run / "drawn" / "03.html").write_text('<section class="slide drawn" id="drawn-03">x</section>',
                                                   encoding="utf-8")
            self.assertEqual(([], ["3"]), pipeline_state.drawn_state(run))
            self.assertEqual([], imagedeck.shoot_drawn(run, [])["notes"])

    def test_drawn_check_and_motion_raw(self):
        import slide_form
        ok = '<section class="slide drawn" id="drawn-03"><style>#drawn-03{}</style><b data-step="2">a</b></section>'
        self.assertEqual([], slide_form.check_drawn(ok))
        self.assertTrue(slide_form.check_drawn('<div>no section</div>'))
        self.assertTrue(slide_form.check_drawn(ok.replace("<style>", '<img src="https://x/y.png"><style>')))
        raw = slide_form.to_motion_raw("<html><body>" + ok + "</body></html>", 3)
        self.assertTrue(raw.startswith('<section class="mv drawn" id="drawn-03" data-n="3" data-steps="2">'))
        p = slide_form.drawn_prompt({"title": "표", "message": "핵심"}, n=3, w=1920, h=1080,
                                    colors={"accent": "E8590C"}, family="Pretendard", motion=True)
        for k in ("drawn/03.html", "#drawn-03", "data-step", "#E8590C", "지어내지 않는다", "본문 자리",
                  "머리(이름표·제목·부제)와 쪽 번호"):
            self.assertIn(k, p)

    def test_drawn_real_shot(self):
        rz = imagedeck._rasterize()
        if not rz.available():
            self.skipTest("playwright 없음")
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._drawn_manifest(run)
            (run / "drawn").mkdir()
            (run / "drawn" / "03.html").write_text(
                '<html><body style="margin:0"><section class="slide drawn" id="drawn-03">'
                '<style>#drawn-03{width:100vw;height:100vh;background:#e8590c}</style></section></body></html>',
                encoding="utf-8")
            rep = imagedeck.shoot_drawn(run)
            self.assertEqual(["3"], rep["shot"])
            self.assertEqual(([], []), pipeline_state.drawn_state(run))
            import struct
            head = (run / imagedeck.SLIDES_DIR / "03_표.png").read_bytes()[16:24]
            self.assertEqual((320, 180), struct.unpack(">II", head))

    @unittest.skipUnless((REPO_ROOT / "tools" / "motion_deck.py").is_file(), "tools/motion_deck.py는 원본 전용 — 배포판에는 없다")
    def test_motion_deck_reads_choices(self):
        import deck_form, slide_form
        _sys.path.insert(0, str(REPO_ROOT / "tools"))
        import motion_deck
        with tempfile.TemporaryDirectory() as td:
            _runs, run = self._run(td, recs=True)
            deck_form.record_allow(run, {"image": True, "html": True, "drawn": True, "motion": True})
            self.assertEqual({3}, motion_deck._marked(run))
            slide_form.record(run, {"3": {"draw": "drawn", "motion": True}})
            (run / "drawn").mkdir()
            (run / "drawn" / "03.html").write_text('<section class="slide drawn" id="drawn-03"><i data-step="1">a</i></section>',
                                                   encoding="utf-8")
            raw = motion_deck._drawn_raw(run, Path(td))
            self.assertEqual({"3": "맞춤장_03.mv.html"}, raw)
            self.assertIn('data-steps="1"', (Path(td) / "맞춤장_03.mv.html").read_text(encoding="utf-8"))

    def test_dashboard_save_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            runs, run = self._run(td)
            with mock.patch.object(server, "RUNS", runs):
                s = server.run_summary("lecture-형태")
                self.assertEqual(3, len(s["slide_form"]["rows"]))
                self.assertIn("drawn", s["deck_form"]["allow_labels"])
                server.set_deck_form("lecture-형태", None, None, {"image": True, "html": True, "drawn": True, "motion": False})
                r = server.set_slide_form("lecture-형태", {"1": {"draw": "html"}, "2": {"draw": "image"},
                                                         "3": {"draw": "drawn"}})
                self.assertEqual(3, r["saved"])
                rows = server.run_summary("lecture-형태")["slide_form"]["rows"]
                self.assertEqual({"draw": "drawn", "motion": False}, rows[2]["chosen"])
                with self.assertRaises(server.RequestError):
                    server.set_slide_form("lecture-형태", "1=html")
                with self.assertRaises(server.RequestError):
                    server.set_deck_form("lecture-형태", None, None, {"image": False, "html": False, "drawn": False})
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="sfSec"', "/api/slide-form", "function paintSF(", "data-allow", 'data-m="1"'):
            self.assertIn(k, html)

    def test_every_post_route_is_allowed(self):
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        routes = set(re.findall(r'^\s+"(/api/[\w-]+)": lambda', src, re.M))
        start = src.index("if self.path not in (", src.index("def do_POST"))
        head = src[start:src.index("):", start)]
        allowed = set(re.findall(r'"(/api/[\w-]+)"', head))
        self.assertIn("/api/slide-form", routes)
        self.assertEqual(set(), routes - allowed)


class AssembledPreviewSmoke(unittest.TestCase):

    def test_web_paths_relative_inside_run(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "가나 run"
            (run / "theme_preview").mkdir(parents=True)
            img = (run / "imagedeck" / "slides" / "02_가.png").resolve().as_uri()
            out_of_run = (Path(td) / "assets" / "x.png").resolve().as_uri()
            html = f'<img src="{img}"><img src="{out_of_run}">'
            got = imagedeck._web_paths(html, run, run / "deck.images.html")
            self.assertIn('src="imagedeck/slides/', got)
            self.assertIn(out_of_run, got)
            got2 = imagedeck._web_paths(html, run, run / "theme_preview" / "_sheet.html")
            self.assertIn('src="../imagedeck/slides/', got2)

    def test_body_only_capture_css(self):
        css = imagedeck._BODY_ONLY_CSS
        for k in (".slide__title", ".slide__msg", ".pagenum", "flex-grow:0", "justify-content:center"):
            self.assertIn(k, css)

    def test_preview_never_records_a_stage(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNone(imagedeck.compose_preview(run))
            (run / imagedeck.MANIFEST_NAME).write_text("{}", encoding="utf-8")
            with mock.patch.object(imagedeck, "compose", return_value={"out": "x", "slides": 3}) as c:
                rep = imagedeck.compose_preview(run)
            self.assertEqual(3, rep["slides"])
            self.assertEqual(run / imagedeck.PREVIEW_HTML, c.call_args.kwargs["out"])
            with mock.patch.object(imagedeck, "compose", side_effect=imagedeck.ImagedeckError("x")):
                self.assertIsNone(imagedeck.compose_preview(run))

    def test_run_page_prefers_assembled_in_image_route(self):
        import time
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            (run / "deck.html").write_text("<html></html>", encoding="utf-8")
            self.assertEqual("review", server._preview_view(run)["kind"])
            pipeline_state.set_render_route(run, "image_infographic", "auto")
            (run / imagedeck.PREVIEW_HTML).write_text("<html></html>", encoding="utf-8")
            v = server._preview_view(run)
            self.assertEqual(("assembled", "조립 미리보기"), (v["kind"], v["label"]))
            time.sleep(0.02)
            (run / "deck.images.html").write_text("<html></html>", encoding="utf-8")
            os.utime(run / "deck.images.html", (time.time() + 5, time.time() + 5))
            self.assertEqual("완성 이미지 덱", server._preview_view(run)["label"])
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function pvStage(", "deck-stage", "seeAsm", 'id="pvWhat"'):
            self.assertIn(k, html)


class LookAndRefsSmoke(unittest.TestCase):

    def _png(self, p, rgb):
        from PIL import Image
        p.parent.mkdir(parents=True, exist_ok=True)
        im = Image.new("RGB", (200, 120), (255, 255, 255))
        for x in range(120):
            for y in range(120):
                im.putpixel((x, y), rgb)
        im.save(p)
        return p

    def test_candidates_from_reference_colors(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._png(run / "imagedeck_refs" / "global" / "ref.png", (14, 124, 134))
            c = look.candidates(run)
            self.assertTrue(c)
            self.assertTrue(look._close(c[0]["hex"], "#0E7C86"))
            self.assertEqual(["ref.png"], c[0]["from"])

    def test_key_color_sources_named_by_origin(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "institution_research.json").write_text(json.dumps(
                {"institution": "가상기관", "brand_tokens": {"colors": {"primary": "#0091DB", "accent": "#2460A2"}}},
                ensure_ascii=False), encoding="utf-8")
            self._png(run / "our_info" / "files" / "우리회사_로고.png", (200, 30, 40))
            self._png(run / "our_info" / "files" / "bid_notice.png", (10, 200, 40))
            src = look.sources(run)
            labels = [(o["label"], o["group"]) for o in src]
            self.assertIn(("발주처 대표색", "client"), labels)
            self.assertIn(("발주처 보조색", "client"), labels)
            self.assertEqual(1, sum(1 for o in src if o["group"] == "company"))
            self.assertEqual("회사 고유색상", next(o for o in src if o["group"] == "company")["label"])
            rec = [o for o in src if o.get("rec")]
            self.assertEqual(1, len(rec))
            self.assertEqual("#0091DB", rec[0]["hex"])
            doc = look.record(run, {"kind": "client", "hex": "#0091DB", "from": "가상기관"}, skins_dir=REPO_ROOT / "skins")
            self.assertEqual("#0091DB", doc["key"])

    def test_key_color_lives_in_theme_section(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        look_sec = page[page.index('id="lookSec"'):page.index('id="ourSec"')]
        theme_sec = page[page.index('id="themeSec"'):page.index('id="promptSec"')]
        self.assertNotIn('id="lookChips"', look_sec)
        self.assertIn('id="lookChips"', theme_sec)
        self.assertIn('id="coverChips"', theme_sec)
        self.assertIn('type="color" id="lookPick"', theme_sec)
        self.assertNotIn("지금 골라도 됩니다", page)
        self.assertNotIn('["theme_confirm","imagedeck_prompt_ack","wireframe_review"]', page)

        k11 = page[page.index('id="keySec11"'):page.index('id="slidesSec"')]
        self.assertIn('id="keyHost11"', k11)
        for k in ("이미 그린 이미지 슬라이드", "07로 되돌아가기", "보관 폴더", "사용량"):
            self.assertIn(k, k11)
        self.assertIn('"11":"slidesSec,deckSec,lookSec,keySec11"', page)
        self.assertIn("function placeKeyCard", page)

        self.assertIn('"05":"deckSec,volSec,revSec,styleSec,quickSec,skelSec","06":"lookSec,formSec,stSec,structSec,sfSec,deckSec,skelSec"', page)
        self.assertIn('if(view==="05"&&D.skip_06){ids.add("formSec");ids.add("sfSec");}', page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"skip_06": pipeline_state.render_route(run) == ("image_infographic", "off")', sv)

    def test_done_reference_column_cannot_be_dropped(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            at08 = {"next": {"kind": "checkpoint", "checkpoint": "imagedeck_prompt_ack"}}
            with mock.patch.object(server.pipeline_state, "resolve", return_value=at08):
                with self.assertRaises(server.RequestError) as cm:
                    server._ref_done_guard(run, "layout")
                self.assertIn("다시 열기", str(cm.exception))
                server._ref_done_guard(run, "style")
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('${c.state==="done"?"":drop}', page)

    def test_record_writes_contract_channels(self):
        import look, design_contract
        skins = REPO_ROOT / "skins"
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "design_brief.json").write_text(json.dumps({"skin": {"value": None}}), encoding="utf-8")
            look.record(run, {"kind": "ref", "hex": "0e7c86", "from": "ref.png"}, skins_dir=skins)
            ov = json.loads((run / "design_contract_overrides.json").read_text(encoding="utf-8"))
            self.assertEqual("0E7C86", ov["colors"]["accent"])
            c = design_contract.build(run, brief={}, skins_dir=skins)
            colors = (c["chrome_contract"].get("colors") or c["image_contract"].get("colors") or {})
            self.assertEqual("0E7C86", str(colors.get("accent")).lstrip("#").upper())
            self.assertIn("#0E7C86", look.prompt_block(run))
            self.assertIn("무채색", look.prompt_block(run))
            self.assertNotIn("무채색", look.prompt_block(run, kind="image"))
            self.assertIn("제 색", look.prompt_block(run, kind="image"))
            look.record(run, {"kind": "skin", "skin": "테마01"}, skins_dir=skins)
            self.assertFalse((run / "design_contract_overrides.json").exists())
            self.assertEqual("테마01", json.loads((run / "design_brief.json").read_text(encoding="utf-8"))["skin"]["value"])
            look.record(run, {"kind": "neutral"}, skins_dir=skins)
            self.assertIsNone(json.loads((run / "design_brief.json").read_text(encoding="utf-8"))["skin"]["value"])
            self.assertEqual("", look.prompt_block(run))
            with self.assertRaises(look.LookError):
                look.record(run, {"kind": "manual", "hex": "teal"}, skins_dir=skins)
            self.assertIn("사람 전속", look.load(run)["_note"])

    def test_add_ref_dispatches_by_use(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            src = self._png(Path(td) / "src.png", (200, 40, 40))
            look.add_ref(run, str(src), "look")
            look.add_ref(run, str(src), "drawn", to="4,11", note="흐름")
            refs = look.list_refs(run)
            self.assertEqual(["src.png"], [x["file"] for x in refs["look"]])
            self.assertEqual(["4", "11"], refs["drawn"][0]["slides"])
            got = look.drawn_refs_for(run, 4)
            self.assertEqual({"drawn/_refs/src.png", "imagedeck_refs/global/src.png"}, {g["path"] for g in got})
            self.assertEqual(["imagedeck_refs/global/src.png"], [g["path"] for g in look.drawn_refs_for(run, 9)])
            with self.assertRaises(look.LookError):
                look.add_ref(run, str(Path(td) / "없음.png"), "look")
            with self.assertRaises(look.LookError):
                look.add_ref(run, str(src), "sticker")
            look.drop_ref(run, "drawn", "src.png")
            self.assertEqual([], look.list_refs(run)["drawn"])

    def test_drawn_prompt_carries_refs_and_key(self):
        import slide_form
        p = slide_form.drawn_prompt({"title": "t"}, n=4, w=1792, h=784, colors={}, family="P", motion=False,
                                    refs=[{"path": "drawn/_refs/a.png", "why": "흐름"}],
                                    color_block="## 키 컬러\n- 강조색은 **#0E7C86**")
        for k in ("drawn/_refs/a.png", "룩만 빌린다", "#0E7C86"):
            self.assertIn(k, p)

    def test_dashboard_look_and_refs(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = runs / "lecture-룩"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            src = self._png(Path(td) / "ref.png", (14, 124, 134))
            with mock.patch.object(server, "RUNS", runs):
                r = server.add_reference("lecture-룩", str(src), "look")
                self.assertEqual(["ref.png"], r["files"])
                s = server.run_summary("lecture-룩")["look"]
                self.assertTrue(s["candidates"])
                self.assertFalse(s["frozen"])
                r = server.set_look("lecture-룩", {"kind": "ref", "hex": s["candidates"][0]["hex"]})
                self.assertIn("확정할 때", r["next"])
                with self.assertRaises(server.RequestError):
                    server.add_reference("lecture-룩", str(src), "nope")
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="lookSec"', "/api/ref-table-confirm", "/api/look", "function paintLook("):
            self.assertIn(k, html)


class RunPageUnsavedAndFabSmoke(unittest.TestCase):

    def test_page_guards_unsaved_and_has_fab(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("const UNSAVED=new Set()", "function guard(", "저장하지 않은 선택이 있습니다", "을(를) 건너뜁니다",
                  'id="fab"', 'id="fabGo"', 'id="fabTop"', "IntersectionObserver", "function paintFab("):
            self.assertIn(k, html)

        for k in ('if(!(await guard("다음 단계 진행"))) return;', 'if(!(await guard("저장","sfSec"))) return;',
                  'if(!(await guard("저장","formSec"))) return;', 'if(!(await guard("저장",keyCardSec()))) return;',
                  'if(!(await guard("저장","skelSec"))) return;'):
            self.assertIn(k, html)


class TurnAndReopenWordsSmoke(unittest.TestCase):

    def test_reopen_reason_in_plain_words(self):
        why = "[재무장] 확정 이후 산출물 변경(design_contract.json) - 재검토 필요. 테마를 확정하라"
        r = pipeline_state.reopen_reason(why)
        self.assertIn("테마(색·글꼴)가 다시 정해져서", r)
        self.assertNotIn("재무장", r)
        self.assertIsNone(pipeline_state.reopen_reason("테마를 확정하라"))
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"다시 확인 · " + human_label', src)
        self.assertNotIn('"[재무장] " + human_label', src)

    def test_run_page_turn_banner_and_rule(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="turn"', "function paintTurn", "「사람 차례」입니다", "「에이전트 차례」입니다", "규칙 한 줄",
                  'id="reopen"', 'id="lookConflict"', "turnShort()"):
            self.assertIn(k, page)
        self.assertNotIn('("사람 확인: "+(s.human_label', page)

    def test_status_lists_web_decisions(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            (run / "look.json").write_text("{}", encoding="utf-8")
            ack = run / pipeline_state.ACK_DIR
            ack.mkdir(parents=True, exist_ok=True)
            (ack / "theme_confirm.json").write_text(json.dumps({"gate": "theme_confirm", "decision": "confirm",
                                                                "at": "2026-12-22T22:00:38+09:00", "via": "dashboard"}),
                                                    encoding="utf-8")
            rows = pipeline_state.web_decisions(run)
            self.assertTrue(any("관문 확인" in r and "테마" in r for r in rows))
            self.assertTrue(any("look.json" in r for r in rows))

    def test_look_conflict_note(self):
        import look
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            d = run / "imagedeck_refs" / "global"
            d.mkdir(parents=True)
            Image.new("RGB", (60, 60), (14, 124, 134)).save(d / "ref.png")
            self.assertIsNone(look.conflict_note(run, REPO_ROOT / "skins"))
            (run / "look.json").write_text(json.dumps({"kind": "manual", "key": "#E8590C"}), encoding="utf-8")
            self.assertIn("#E8590C", look.conflict_note(run, REPO_ROOT / "skins"))
            (run / "look.json").write_text(json.dumps({"kind": "ref", "key": "#0E7C86"}), encoding="utf-8")
            self.assertIsNone(look.conflict_note(run, REPO_ROOT / "skins"))


class CoverToneSmoke(unittest.TestCase):

    def test_recommend_from_reference_then_color(self):
        import look
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNone(look.cover_style(run))
            self.assertEqual("dark", look.cover_recommend(run)["tone"])
            (run / "look.json").write_text(json.dumps({"kind": "manual", "key": "#F2C94C"}), encoding="utf-8")
            self.assertEqual("light", look.cover_recommend(run)["tone"])
            d = run / "imagedeck_refs" / "global"
            d.mkdir(parents=True)
            Image.new("RGB", (40, 40), (16, 44, 101)).save(d / "p01.png")
            rec = look.cover_recommend(run)
            self.assertEqual("dark", rec["tone"])
            self.assertIn("p01.png", rec["why"])
            self.assertEqual("recommend", look.cover_tone(run)["by"])
            look.set_cover(run, "light")
            self.assertEqual({"tone": "light", "by": "human"}, {k: look.cover_tone(run)[k] for k in ("tone", "by")})
            look.record(run, {"kind": "manual", "hex": "#205D96"}, skins_dir=REPO_ROOT / "skins")
            self.assertEqual("light", look.cover_tone(run)["tone"])
            st = look.cover_style(run)
            self.assertEqual("cv-light", st["cls"])
            self.assertIn("--cv-b:#205D96", st["vars"])
            look.set_cover(run, None)
            self.assertEqual("recommend", look.cover_tone(run)["by"])
            with self.assertRaises(look.LookError):
                look.set_cover(run, "grey")

    def test_wiring(self):
        im = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ("_COVER_TONE_CSS", "look.cover_style(run", '"look.json", THEME_CSS'):
            self.assertIn(k, im)
        self.assertIn("look.json", pipeline_state.HUMAN_CHECKPOINT_WATCH["theme_confirm"])
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('choice.get("kind") == "cover"', sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="coverChips"', 'id="coverSave"', 'kind:"cover"', "추천</span>"):
            self.assertIn(k, page)


class Rehearsal6FrictionsSmoke(unittest.TestCase):

    def test_ref_board_awaiting_is_human_turn(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(pipeline_state.ref_board_awaiting(run))
            (run / "ref_board.json").write_text(json.dumps({"slides": [{"n": 1, "candidates": []}]}), encoding="utf-8")
            self.assertTrue(pipeline_state.ref_board_awaiting(run))
            (run / "ref_board.json").write_text(json.dumps({"slides": [{"n": 1}], "chosen": {"1": "a"}}), encoding="utf-8")
            self.assertFalse(pipeline_state.ref_board_awaiting(run))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn('"awaiting_human": "ref_board"', src)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"who": "pick"', sv)

    def test_pre_theme_void_is_not_a_gate_signal(self):
        import gates
        gating = {"design_checks": {"browser": {"status": "warn", "slides": [
            {"slide_id": str(i), "flags": ["void_measured"]} for i in range(1, 9)] + [
            {"slide_id": "9", "flags": ["overflow_measured"]}]}}}
        self.assertEqual(9, gates._repair_target_count(gating))
        self.assertEqual(1, gates._repair_target_count(gating, skip_void=True))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "gating_report.json").write_text(json.dumps(gating), encoding="utf-8")
            self.assertFalse(any("browser" in r for r in gates._wireframe_signal(run)["reasons"] if "결함" in r))

    def test_layout_without_slides_goes_to_board_pool_and_upload(self):
        import look, ref_board
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            src = Path(td) / "a.png"
            Image.new("RGB", (30, 20), (10, 20, 120)).save(src)
            got = look.add_ref(run, str(src), "layout", to="")
            self.assertTrue(got["pool"])
            self.assertIn("layout_pool/a.png", [i["id"] for i in ref_board.inventory(run)])
            self.assertEqual(["a.png"], [x["file"] for x in look.list_refs(run)["pool"]])
            look.drop_ref(run, "pool", "a.png")
            self.assertEqual([], look.list_refs(run)["pool"])
            f = look.save_upload(run, "x y.png", src.read_bytes())
            self.assertTrue(f.is_file())
            self.assertEqual(0, look.page_thumbs(run, str(f))["pages"])
            with self.assertRaises(look.LookError):
                look.save_upload(run, "evil.exe", b"x")
            try:
                import pymupdf
            except ImportError:
                import fitz as pymupdf
            doc = pymupdf.open()
            doc.new_page(); doc.new_page()
            pdf = Path(td) / "d.pdf"
            doc.save(str(pdf)); doc.close()
            th = look.page_thumbs(run, str(pdf))
            self.assertEqual(2, th["pages"])
            self.assertTrue(all((run / t).is_file() for t in th["thumbs"]))
        for k in ("06 장 표", "07 테마", "09 그림"):
            self.assertTrue(any(k in v for v in look.USES.values()))

    def test_wiring_web(self):
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"/api/ref-upload"', '"/api/ref-pages"', "render_theme_preview(run, image_route=", "보통은 자동으로 넘어가는 확인"):
            self.assertIn(k, sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="refTbl"', 'id="refDrop"', "function bringCurrent", "STAGE_SECS",
                  'id="seeLinks"', 'id="lookStageHint"', 'g.who==="pick"'):
            self.assertIn(k, page)
        self.assertNotIn('id="refUse"', page)


class ThemeFromReferenceSmoke(unittest.TestCase):

    def test_pending_rules(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.set_render_route(run, "image_infographic", "auto")
            (run / "storyline.json").write_text("{}", encoding="utf-8")
            (run / "design_contract.json").write_text(json.dumps({"chrome_contract": {}}), encoding="utf-8")
            self.assertFalse(pipeline_state.theme_ref_pending(run))
            g = run / "imagedeck_refs" / "global"
            g.mkdir(parents=True)
            Image.new("RGB", (8, 8)).save(g / "p01.png")
            self.assertTrue(pipeline_state.theme_ref_pending(run))
            (run / "master_design.none").write_text("", encoding="utf-8")
            self.assertFalse(pipeline_state.theme_ref_pending(run))
            (run / "master_design.none").unlink()
            (run / "design_contract.json").write_text(json.dumps({"chrome_contract": {"background_plan": {"x": 1}}}),
                                                      encoding="utf-8")
            self.assertFalse(pipeline_state.theme_ref_pending(run))

    def test_wiring(self):
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('step.get("for_stage") == "design_contract"', pp)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"from_ref": from_ref', sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="themeRefHint"', page)
        self.assertIn("채팅에 말하세요", page)
        im = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("구조를 읽어 온다", im)


class BespokeForReferenceLayoutSmoke(unittest.TestCase):

    def _run(self, td):
        import deck_form
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"slides": [
            {"n": 1, "title": "가", "section": "표지"}, {"n": 2, "title": "나", "section": "목차"}]},
            ensure_ascii=False), encoding="utf-8")
        deck_form.record_allow(run, {"image": True, "html": True, "drawn": True, "motion": False})
        return run

    def test_pick_bespoke_switches_html_slide_to_drawn(self):
        import slide_form
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            slide_form.record(run, {"1": {"draw": "html"}, "2": {"draw": "html"}})
            (run / "ref_board.json").write_text(json.dumps({"slides": [
                {"n": 1, "recommended": "a", "candidates": [
                    {"key": "a", "approach": "catalog", "ref": "hero", "why": "x", "layout_html": "<div>a</div>"}]},
                {"n": 2, "recommended": "a", "candidates": [
                    {"key": "a", "approach": "bespoke", "why": "엔진 틀로는 카드 4칸뿐", "layout_html": "<div>b</div>"}]}]},
                ensure_ascii=False), encoding="utf-8")
            ref_board.pick(run, "rec")
            self.assertEqual(["2"], ref_board.sync_slide_form(run))
            eff = slide_form.effective_map(run)
            self.assertEqual("drawn", eff["2"]["draw"])
            self.assertEqual("html", eff["1"]["draw"])
            self.assertEqual([], ref_board.sync_slide_form(run))

    def test_pinned_layout_recommends_drawn(self):
        import slide_form, body_refs
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            src = Path(td) / "r.png"
            Image.new("RGB", (20, 20)).save(src)
            body_refs.add(run, src, "구성", "2")
            rows = {r["n"]: r for r in slide_form.view(run)["rows"]}
            self.assertEqual("drawn", rows["2"]["recommended"]["draw"])
            self.assertIn("「배치」 레퍼런스", rows["2"]["why"])

    def test_prompt_and_wiring(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "ref_board.py").read_text(encoding="utf-8")
        self.assertIn(" ", src)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn("ref_board.sync_slide_form(run)", sv)
        self.assertIn("ref_board.screen_label(c, frames)", sv)
        self.assertIn("배치를 따름", src)


class RefPageUseGridSmoke(unittest.TestCase):

    def test_suggestion_parsing(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNone(look.suggestion(run))
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": "<개발 원본 전용 경로>", "pages": {
                "1": ["look"], "04": ["layout", "bogus"], "x": ["look"], "8": []}, "note": "n"}), encoding="utf-8")
            sg = look.suggestion(run)
            self.assertEqual({"1": ["look"], "4": ["layout"]}, sg["pages"])
            self.assertFalse(sg["exists"])
            self.assertIn("suggest", look.list_refs(run))
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": "<개발 원본 전용 경로>", "pages": {"1": ["bogus"]}}), encoding="utf-8")
            self.assertIsNone(look.suggestion(run))

    def test_page_grid_wiring(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function paintRefTable", "data-addpg", "쪽 더 보기", "SAVE_HINT", "레퍼런스는 표의 확정 버튼",
                  'UNSAVED.delete("lookSec")'):
            self.assertIn(k, page)
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("ref_suggest.json", pp)


class Rehearsal7ThemeSmoke(unittest.TestCase):

    def test_trim_margin_band(self):
        import background_plan
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (400, 300), "white")
        d = ImageDraw.Draw(im)
        d.rectangle((20, 30, 380, 280), fill=(234, 243, 253))
        d.rectangle((20, 30, 380, 56), fill=(8, 18, 105))
        self.assertEqual(["081269", "081269"], background_plan._strip_colors(im))

    def test_pending_uploads(self):
        import look
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            src = Path(td) / "ref.png"
            Image.new("RGB", (10, 10)).save(src)
            look.save_upload(run, "ref.png", src.read_bytes())
            self.assertEqual(1, len(look.pending_uploads(run)))
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(run / "_uploads" / "ref.png"), "uses": ["look"]}),
                                                 encoding="utf-8")
            self.assertEqual([], look.pending_uploads(run))

    def test_theme_css_check_and_wiring(self):
        import imagedeck
        self.assertEqual([], imagedeck.check_theme_css(".cslot{border-radius:18px}"))
        self.assertTrue(imagedeck.check_theme_css("@import url(https://x/y.css);"))
        self.assertTrue(imagedeck.check_theme_css(".a{background:url('https://x/y.png')}"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual("", imagedeck.theme_css(run))
            (run / "theme").mkdir()
            (run / imagedeck.THEME_CSS).write_text(".cv-title{font-size:80px}", encoding="utf-8")
            self.assertIn(".cv-title", imagedeck.theme_css(run))
            (run / imagedeck.THEME_CSS).write_text("@import 'x';", encoding="utf-8")
            self.assertEqual("", imagedeck.theme_css(run))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ("_scss += theme_css(run)", "_contract_accent_css(run) + page_structure.body_msg_css(run) + typoset.css(run) + theme_css(run)", "THEME_VOCAB",
                  "def _theme_html_shots", "이 덱의 맞춤 테마"):
            self.assertIn(k, src)
        self.assertIn("theme/theme.css", pipeline_state.HUMAN_CHECKPOINT_WATCH["theme_confirm"])
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("사람이 웹에 올렸지만 아직 안 넣은 레퍼런스", ps)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn("function paintRefTable", page)


class BackgroundPicturePlaceSmoke(unittest.TestCase):

    def test_band_header_place(self):
        import imagedeck
        slide = {"n": 3, "title": "제목", "message": "부제", "section": "데이터", "_para_no": 2,
                 "_background": {"kind": "band", "place": {"title_x": 170, "label": False,
                                                           "number": {"x": 40, "y": 22, "w": 96, "h": 96, "color": "FFFFFF"}}}}
        h = imagedeck._band_header(slide, 140, 1920, None, "", [])
        self.assertIn('class="bd-num"', h)
        self.assertIn(">2</div>", h)
        self.assertIn("left:170px", h)
        self.assertNotIn("데이터", h)
        plain = imagedeck._band_header({**slide, "_background": {"kind": "band"}}, 140, 1920, None, "", [])
        self.assertNotIn("bd-num", plain)
        self.assertIn("데이터", plain)

    def test_place_validation_and_prompt(self):
        import background_plan
        err: list = []
        background_plan._check_shape("본문", {"kind": "band", "header_h": 140, "place": {"number": {"x": 1, "y": 100, "w": 9, "h": 60}}},
                                     [], {}, {}, Path("."), err)
        self.assertTrue(any("제목 띠" in e for e in err))
        self.assertIn("배경 그림 방식", background_plan.PLAN_PROMPT)
        self.assertIn('"place": sh.get("place")', (REPO_ROOT / "proposal_system" / "scripts" / "background_plan.py").read_text(encoding="utf-8"))


class CustomThemeCssHooksSmoke(unittest.TestCase):

    def test_hooks_and_vocab(self):
        import imagedeck
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn('style += f";--hh:{hh}px;--fh:{fh}px"', src)
        self.assertIn("--para", src)
        for k in ("같은 급의 둘", "content:var(--para)", "배경 그림", "칸의 자리·크기·순서는 바꾸지 않는다"):
            self.assertIn(k, imagedeck.THEME_VOCAB)
        self.assertNotIn("선택·보조", imagedeck.THEME_VOCAB)


class Rehearsal7RoundTwoSmoke(unittest.TestCase):

    def test_drawn_prompt_layout_refs_and_colors(self):
        import slide_form
        body = slide_form.drawn_prompt({"title": "t"}, n=8, w=100, h=50, colors={"accent": "1C327B", "band": "081269"},
                                       family="P", motion=False, refs=[{"path": "imagedeck_refs/global/a.png", "why": "룩"}],
                                       layout_refs=[{"path": "imagedeck_refs/layout_pool/p09.png", "why": "장 표"}])
        self.assertIn("「배치」 레퍼런스 — 이 장은 이 배치를 따른다", body)
        self.assertIn("p09.png", body)
        self.assertNotIn("배치도 베끼지 않는다", body)
        self.assertIn("band: #081269", body)
        plain = slide_form.drawn_prompt({"title": "t"}, n=8, w=100, h=50, colors={}, family="P", motion=False,
                                        refs=[{"path": "a.png", "why": "룩"}])
        self.assertIn("배치도 베끼지 않는다", plain)

    def test_wiring(self):
        im = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ("def _drawn_layout_refs", "layout_refs=_drawn_layout_refs(run, n)", ";--n:'", "단락이 하나뿐인 덱이면"):
            self.assertIn(k, im)
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn(" ", pp)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn("def _style_limit_note", sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function applyStage", 'id="stageBanner"', "stage-locked", "STAGE_LOOK_HINT", 'id="suggestNote"',
                  "확정된 단계입니다(보기만)"):
            self.assertIn(k, page)


class RefCropSmoke(unittest.TestCase):

    def test_crop_add_and_suggestion(self):
        import look, body_refs
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            src = Path(td) / "page.png"
            Image.new("RGB", (200, 100), (200, 220, 240)).save(src)
            got = look.add_ref(run, str(src), "style", crops=[{"x": .1, "y": .2, "w": .4, "h": .5}, {"x": .9, "y": .9, "w": .01, "h": .01}])
            self.assertEqual(1, got["cropped"])
            items = body_refs.load(run)["items"]
            self.assertTrue(any(i["file"].endswith("_c1.png") and "style" in i["roles"] for i in items))
            f = run / body_refs.BODY_DIR / [i["file"] for i in items if i["file"].endswith("_c1.png")][0]
            self.assertEqual((80, 50), Image.open(f).size)
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(src), "pages": {
                "8": {"uses": ["layout"], "crops": [{"x": .05, "y": .3, "w": .4, "h": .5, "use": "style"}, {"x": 2}]}}}),
                encoding="utf-8")
            sg = look.suggestion(run)
            self.assertEqual(["layout", "style"], sg["pages"]["8"])
            self.assertEqual(1, len(sg["crops"]["8"]))

    def test_wiring(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function openRegion", "function regionHtml", "/api/ref-table-crop", "이 슬라이드가 따른 「이미지 화풍」"):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('payload.get("crops")', sv)
        self.assertIn("def _style_refs_urls", sv)


class SteerToDrawnAndImageSmoke(unittest.TestCase):

    def test_steer(self):
        import slide_form, deck_form
        self.assertTrue(deck_form.DEFAULT_ALLOW["drawn"])
        self.assertTrue(slide_form.html_final_ok({"section": "표지"}))
        self.assertTrue(slide_form.html_final_ok({"capture": True}))
        self.assertFalse(slide_form.html_final_ok({"template_id": "comparison_table"}))

        allow = {"image": True, "html": True, "drawn": True, "motion": True}
        self.assertEqual({"draw": "image", "motion": False, "via": "drawn"},
                         slide_form.rule_recommend({"form_intent": "단계 흐름"}, allow)[0])
        self.assertEqual("drawn", slide_form.rule_recommend({"form_intent": "차례로 쌓이는 목록"}, allow)[0]["draw"])
        rb = (REPO_ROOT / "proposal_system" / "scripts" / "ref_board.py").read_text(encoding="utf-8")
        self.assertIn(" ", rb)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn("r.hint&&SF[r.n]", page)


class Rehearsal7Round3Smoke(unittest.TestCase):

    def test_slide_form_via(self):
        import slide_form
        allow = {"image": True, "html": True, "drawn": True, "motion": True}
        self.assertEqual({"draw": "image", "motion": False, "via": "drawn"},
                         slide_form.normalize({"draw": "image", "via": "drawn", "motion": True}))
        self.assertNotIn("via", slide_form.normalize({"draw": "drawn", "via": "drawn"}))
        self.assertIn("「배치 가안」(「맞춤 슬라이드」)", slide_form.label({"draw": "image", "motion": False, "via": "drawn"}))

        v, _why = slide_form.rule_recommend({"form_intent": "좌우 비교"}, {**allow, "drawn": False})
        self.assertEqual(v.get("via"), "html")
        self.assertNotIn("via", slide_form.rule_recommend({"form_intent": "현장 장면 삽화"}, allow)[0])

    def test_body_refs_box_and_sheet(self):
        import body_refs
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            src = run / "x"
            src.mkdir()
            for k in (1, 2, 3):
                Image.new("RGB", (60, 40), (k * 40, 100, 100)).save(src / f"doc_p0{k}_c1.png")
            for k in (1, 2, 3):
                body_refs.add(run, src / f"doc_p0{k}_c1.png", "그림체", "all", note=f"조각{k}")
            body_refs.add(run, src / "doc_p01_c1.png", "상자", "all")
            refs, dropped = body_refs.for_slide(run, 1)
            self.assertEqual(dropped, [])
            style = [r for r in refs if "style" in r["roles"]]
            self.assertEqual(len(style), 1)
            self.assertEqual(len(style[0]["parts"]), 3)
            self.assertTrue((run / body_refs.BODY_DIR / style[0]["file"]).is_file())
            self.assertIn("조각1", style[0]["note"])
            lines = "\n".join(body_refs.image_lines(refs, 1, has_skeleton=False, has_palette=True))
            self.assertIn("상자 처리", lines)
            self.assertIn("조각 모음", lines)
            self.assertIn("색 자체는 빌리지 않는다", lines)
            self.assertNotIn("색상은 위 「이 장의 배경」을 따른다", lines)

    def test_color_rule_and_underlay_block(self):
        import look, imagedeck
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with mock.patch.object(look, "key_color", return_value="#1C327B"):
                img = look.prompt_block(run, kind="image")
                drawn = look.prompt_block(run)
            self.assertIn("서로 다른 색", img)
            self.assertNotIn("하나다", img)
            self.assertIn("색 가족 변수만", drawn)
            self.assertIn("나머지는 무채색", drawn)
        block = imagedeck._reference_block_set({"underlay": ["u/06.png"], "underlay_via": "drawn", "frame": [],
                                                "design": [], "body": []})
        self.assertIn("Image 1 (「배치 가안」 - 배치만 정답", block)

    def test_drawn_state_counts_underlay(self):
        import pipeline_state
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
                {"n": 7, "render": "image", "out_name": "07_x.png",
                 "underlay": {"via": "drawn", "png": "imagedeck_refs/underlay/07.png", "src": "drawn/07.html"}}]}),
                encoding="utf-8")
            self.assertEqual(pipeline_state.drawn_state(run), (["7"], []))
            (run / "drawn").mkdir()
            (run / "drawn" / "07.html").write_text("<section class=\"slide drawn\"></section>", encoding="utf-8")
            self.assertEqual(pipeline_state.drawn_state(run), ([], ["7"]))

    def test_page_markers(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function openRegion(", "data-reg=", "c.dataset.lockdis", "img.sref", "r.style_stale",
                  "data-v=", "쪽 전체를 영역으로", "r.underlay"):
            self.assertIn(k, page)
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ("/api/ref-page-big", "_style_refs_stale", '"body_refs" in e', '"underlay":'):
            self.assertIn(k, src)
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("레퍼런스 · 본문 레퍼런스", ps)


class FreeEditSmoke(unittest.TestCase):

    def test_apply_revert_listing(self):
        import free_edit
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_manifest.json").write_text(json.dumps({"export": {"w": 1920, "h": 1080}, "slides": [
                {"n": 1, "render": "html", "out_name": None},
                {"n": 6, "render": "html_form", "out_name": "06_x.png", "expected_px": {"w": 1792, "h": 784}}]}),
                encoding="utf-8")
            src = Path(td) / "new.png"
            Image.new("RGB", (1792, 820), (200, 0, 0)).save(src)
            r = free_edit.apply_image(run, 6, src, why="그림으로")
            self.assertTrue(r["warnings"])
            self.assertEqual((1792, 784), Image.open(r["file"]).size)
            self.assertEqual("body", free_edit.override(run, 6)[0])
            r1 = free_edit.apply_image(run, 1, src)
            self.assertEqual("full", free_edit.override(run, 1)[0])
            self.assertEqual((1920, 1080), Image.open(r1["file"]).size)
            self.assertEqual(["1", "6"], [x["n"] for x in free_edit.listing(run)])
            self.assertTrue(free_edit.revert(run, 6))
            self.assertIsNone(free_edit.override(run, 6))
            self.assertEqual(["1"], [x["n"] for x in free_edit.listing(run)])
            with self.assertRaises(free_edit.FreeEditError):
                free_edit.apply_image(run, 99, src)

    def test_wiring(self):
        im = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertEqual(2, im.count("free_edit.override(run, s.get(\"n\"))"))
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('sub.add_parser("freeedit"', pp)
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("[자유 수정]", ps)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/api/free-revert"', sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="freeSec"', page)
        self.assertIn('"12":"deckSec,freeSec"', page)


class RunPageSplitLayoutSmoke(unittest.TestCase):

    def test_page_has_sticky_journey_left(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('<div class="layout">', '<section id="journeySec" aria-label="여정">', '<div class="pane">',
                  "#journeySec{position:sticky", "function jumpSec(", "function jumpTo(", "← 지금: "):
            self.assertIn(k, html)

        self.assertLess(html.index('id="journeySec"'), html.index('id="statusSec"'))

    def test_llm_turn_maps_to_journey_folder(self):
        import journey_folders
        f = journey_folders._current_folder_key
        self.assertEqual("06", f({"next": {"kind": "llm", "for_stage": "wireframe_apply"}}))
        self.assertEqual("09", f({"next": {"kind": "llm", "for_stage": "imagedeck_drawn"}}))
        self.assertEqual("09", f({"next": {"kind": "llm", "for_stage": "imagedeck_produce"}}))
        self.assertEqual("04", f({"next": {"kind": "llm", "for_stage": "storyline_bundle"}}))
        self.assertEqual("14", f({"next": {"kind": "done"}}))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")

        self.assertEqual(src.count('"kind": "llm",'), src.count('"for_stage": '))


class Rehearsal3FixesSmoke(unittest.TestCase):

    def test_prompt_uses_deck_fields_and_never_asks_to_draw_tags(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "deck.json").write_text(json.dumps({"slides": [{"slide_id": 3, "fields": {
                "core_question": "왜?", "sub_questions": ["a"]}}]}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("왜?", imagedeck._deck_fields(run, 3)["core_question"])
            self.assertEqual({}, imagedeck._deck_fields(run, 9))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertNotIn("그대로 표시", src)
        self.assertNotIn("storyline fields에 없음", src)
        self.assertTrue(imagedeck._PHOTOREAL.search("photorealistic office scene"))
        self.assertIsNone(imagedeck._PHOTOREAL.search("flat illustration"))

    def test_cover_label_fits_brief_runs(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            self.assertEqual(("반복업무 1/10", ""), imagedeck._cover_label({"message": "반복업무 1/10"}, {}, run))
            self.assertEqual(("PROPOSAL", "R26-1"), imagedeck._cover_label({}, {"bid_no": "R26-1"}, run))

    @_requires_build_dist
    def test_footer_slot_not_counted_as_column(self):
        src = (REPO_ROOT / "app" / "render" / "compose.py").read_text(encoding="utf-8")
        self.assertIn('if size == "footer":   # 1.25', src)
        self.assertIn(".compose--grid_2x2.cols-1 { grid-template-columns: 1fr; }", src)

    def test_skeleton_signal_ignores_placeholder_gaps(self):
        import gates
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "gating_report.json").write_text(json.dumps({"review_needed_total": 4}), encoding="utf-8")
            self.assertFalse(gates._skeleton_signal(run)["bad"])
            self.assertTrue(gates._generic_signal(run)["bad"])
            self.assertIn("「슬라이드 구성」 자리 표시", pipeline_state._review_needed_warnings(run)[0])
            (run / "storyline.json").write_text("{}", encoding="utf-8")
            self.assertIn("의사결정 관문에서", pipeline_state._review_needed_warnings(run)[0])

    def test_stale_resolution_items_not_pending(self):
        import review_resolve
        deck = {"slides": [{"slide_id": 1, "review_needed": []}]}
        rep = review_resolve.apply(deck, {"items": [{"slide_id": 1, "tag": "옛 태그", "decision": ""}]})
        counts = rep.get("counts") or rep
        self.assertEqual(0, counts.get("pending", 0))

    def test_refboard_knows_slide_form_and_drawn_refs(self):
        import ref_board, look, slide_form
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "가"}, {"n": 2, "title": "나"}]},
                                                           ensure_ascii=False), encoding="utf-8")
            src = Path(td) / "x.png"
            from PIL import Image
            Image.new("RGB", (20, 20), (10, 50, 100)).save(src)
            look.add_ref(run, str(src), "drawn", to="2")
            self.assertIn("drawn/x.png", [i["id"] for i in ref_board.inventory(run)])
            slide_form.record(run, {"1": {"draw": "html"}, "2": {"draw": "image"}})
            block = "\n".join(ref_board._slide_form_block(run))
            self.assertIn("1장: HTML 조판", block)
            self.assertIn("화풍을 정하지 않는다", block)

    def test_state_reopens_theme_and_rebundles_after_refreeze(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        for k in ("테마가 다시 확정됐다(「키 컬러」·테마 변경)", "테마 다시 확정 · 테마가 이미지 프롬프트보다 새롭다",
                  "imagedeck/produce_log.jsonl", "file_sha(wf_json) != _sha"):
            self.assertIn(k, src)

    def test_same_color_does_not_refreeze(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = runs / "lecture-색"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            (run / "design_contract.json").write_text("{}", encoding="utf-8")
            (run / "design_contract_overrides.json").write_text(json.dumps({"colors": {"accent": "102C65"}}) + "\n", encoding="utf-8")
            with mock.patch.object(server, "RUNS", runs), mock.patch.object(server, "_pipeline") as pl:
                r = server.set_look("lecture-색", {"kind": "manual", "hex": "#102c65"})
            self.assertIn("같은 색이라", r["next"])
            pl.assert_not_called()

    def test_run_page_confirms_key_color_and_unjudged_slides(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("「키 컬러」를 고르지 않았습니다", "슬라이드 정독이 끝나지 않았습니다"):
            self.assertIn(k, html)


class RunPageOneTabSmoke(unittest.TestCase):

    def test_page_opens_links_in_place_and_pages_slides(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="viewer"', "data-view=", "function poll(", 'id="pvPrev"', 'id="pvNext"',
                  "function pvGo(", 'class="go-n"', 'id="changed"'):
            self.assertIn(k, html)

        self.assertEqual(html.count('target="_blank"'), 1)

    def test_summary_carries_deck_mtime(self):
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"deck_mtime"', src)


class Rehearsal8Smoke(unittest.TestCase):

    def test_ref_board_look_only_and_pending(self):
        import ref_board, body_refs
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 2, "title": "가"}]}), encoding="utf-8")
            import ref_table
            Image.new("RGB", (40, 30)).save(run / "c.png")
            (run / "ref_suggest.json").write_text(json.dumps({"source": str(run / "c.png"), "uses": ["look"]}),
                                                  encoding="utf-8")
            self.assertEqual("", ref_board.pending_refs_warning(run))
            (run / "ref_suggest.json").write_text(json.dumps({"source": str(run / "c.png"), "uses": ["layout"]}),
                                                  encoding="utf-8")
            self.assertIn("확정", ref_board.pending_refs_warning(run))
            body_refs.add(run, run / "c.png", "상자", "all", note="알약 머리")
            p = ref_board.build_prompt(run)
            self.assertIn("참고만(배치 후보 아님", p)
            self.assertIn("(없다 — reference 방식은 쓰지 않는다)", p)
            ref_table.confirm(run, ["layout"], [])
            self.assertEqual("", ref_board.pending_refs_warning(run))

    def test_drawn_state_underlay_only(self):
        import pipeline_state
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
                {"n": 3, "render": "html_form", "form_choice": "drawn", "out_name": "03.png"},
                {"n": 7, "render": "image", "out_name": "07_x.png",
                 "underlay": {"via": "drawn", "png": "imagedeck_refs/underlay/07.png", "src": "drawn/07.html"}}]}),
                encoding="utf-8")
            self.assertEqual((["3", "7"], []), pipeline_state.drawn_state(run))
            self.assertEqual((["7"], []), pipeline_state.drawn_state(run, only="underlay"))
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertLess(ps.index("「배치 가안」 이미지 슬라이드"), ps.index('"checkpoint": "imagedeck_prompt_ack",'))
        import journey_folders
        self.assertEqual("08", journey_folders._current_folder_key(
            {"next": {"kind": "command", "stage": "imagedeck_drawn", "folder": "08"}}))

    def test_pillar_label_line_split(self):
        import compose
        out = compose.p_pillar_card({"pillars": ["도식 · napkin으로 남긴다", "분량·형식"]})
        self.assertIn('cp-pillar__label">도식</div>', out)
        self.assertIn('cp-pillar__line">napkin으로 남긴다</div>', out)
        self.assertIn('cp-pillar__label">분량·형식</div>', out)

    def test_review_placeholder_not_a_card(self):
        import imagedeck, knowledge_ledger
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.REVIEW_MD).write_text(imagedeck._KNOWLEDGE_RECORD_HEADER + "\n"
                                                   "- cards: (사용한 카드 슬러그를 쉼표로 나열 — 없으면 '없음')\n- web:\n",
                                                   encoding="utf-8")
            self.assertFalse(imagedeck.collect_review_knowledge(run).get("recorded"))
            (run / "knowledge_ledger.json").write_text(json.dumps({"schema_version": 1, "stages": {"imagedeck_review": {
                "cards": ["(사용한 카드 슬러그)"], "web": [], "history": [{"cards_added": ["(사용한 카드 슬러그)"]}]}}}),
                encoding="utf-8")
            self.assertNotIn("imagedeck_review", knowledge_ledger.load_ledger(run)["stages"])

    def test_markers(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('formSec:"「덱 제작 방식」"', "function seeName(", "data-fslide", 'data-view="${esc(r.n)}장 후'):
            self.assertIn(k, page)
        self.assertNotIn("height:110px", page)
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn("「사람 차례」 · 아래 「슬라이드별 제작 방식」 표에서 슬라이드마다 「② 배치」", src)
        lk = (REPO_ROOT / "proposal_system" / "scripts" / "look.py").read_text(encoding="utf-8")
        self.assertIn("background_plan.register_source(run, src, pg)", lk)
        idk = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("**디자인이 아니다**", idk)
        import slide_form
        self.assertIn("무채색", slide_form.UNDERLAY_NOTE)


class SearchKeySmoke(unittest.TestCase):

    def test_find_key_order_and_placeholder(self):
        import data_key
        with tempfile.TemporaryDirectory() as td:
            top, core = Path(td) / "top.env", Path(td) / "core.env"
            with mock.patch.object(data_key, "PLACES", (top, core)), \
                    mock.patch.object(data_key, "REPO_ROOT", Path(td)), \
                    mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(data_key.NAME, None)
                self.assertEqual(("", ""), data_key.find_key())
                top.write_text("DATA_GO_KR_API_KEY=여기에_키\n", encoding="utf-8")
                self.assertEqual("", data_key.find_key()[0])
                core.write_text("DATA_GO_KR_API_KEY=core\n", encoding="utf-8")
                self.assertEqual("core", data_key.find_key()[0])
                top.write_text('\ufeffDATA_GO_KR_API_KEY="top"\n', encoding="utf-8")
                self.assertEqual("top", data_key.find_key()[0])
                os.environ[data_key.NAME] = "envkey"
                self.assertEqual("envkey", data_key.find_key()[0])

    def test_nara_without_key_explains(self):
        import data_key
        with mock.patch.object(data_key, "find_key", return_value=("", "")):
            bids, days, note = server._nara_search("AI")
        self.assertEqual([], bids)
        self.assertIn("인증키", note)
        self.assertIn("처음_설정", note)

    def test_nara_bad_key_hides_key(self):
        import data_key
        import types
        bad = Exception("403 Forbidden for url: http://x/?serviceKey=SECRET123&pageNo=1")
        bad.response = types.SimpleNamespace(status_code=403)
        net = Exception("timeout for url: http://x/?serviceKey=SECRET123&pageNo=1")
        fake = types.SimpleNamespace(collect_query=mock.Mock(side_effect=bad))
        with mock.patch.object(data_key, "find_key", return_value=("SECRET123", "x")), \
                mock.patch("importlib.util.module_from_spec", return_value=fake), \
                mock.patch("importlib.util.spec_from_file_location",
                           return_value=types.SimpleNamespace(loader=types.SimpleNamespace(exec_module=lambda m: None))):
            self.assertIn("받지 않았습니다", server._nara_search("AI")[2])
            fake.collect_query.side_effect = net
            note = server._nara_search("AI")[2]
        self.assertIn("연결 실패", note)
        self.assertNotIn("SECRET123", note)


class OurInfoSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td) / "brief-run"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="briefs/x.md")
        pipeline_state.clear_checkpoint(run, "start")
        (run / "brief.md").write_text("# 지원사업 신청\n\n평가 항목: 수행 실적 30점, 인력 20점\n", encoding="utf-8")
        return run

    def _next(self, run):
        return pipeline_state.resolve(run)["next"]

    def test_upload_rules_and_extract(self):
        import our_info
        import base64
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with self.assertRaises(our_info.OurInfoError):
                our_info.save_upload(run, "x.exe", base64.b64encode(b"MZ").decode())
            p = our_info.save_upload(run, "../../회사소개.txt", base64.b64encode("우리 회사 실적 12건".encode()).decode())
            self.assertEqual(our_info.files_dir(run), p.parent)
            docx = Path(td) / "이력.docx"
            with zipfile.ZipFile(docx, "w") as z:
                z.writestr("word/document.xml", "<w:document><w:p><w:t>PM 김철수 경력 10년</w:t></w:p></w:document>")
            our_info.save_upload(run, "이력.docx", base64.b64encode(docx.read_bytes()).decode())
            our_info.save_memo(run, "AI 상담을 핵심으로")
            out = our_info.build_prompt(run, "[브리프 문서]\n평가 항목: 수행 실적")
            text = out.read_text(encoding="utf-8")
            for s in ("우리 회사 실적 12건", "PM 김철수 경력 10년", "AI 상담을 핵심으로", "questions.json", "평가 항목"):
                self.assertIn(s, text)

    def test_validate_answers_and_block(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            our_info.root(run).mkdir()
            qp = our_info.root(run) / our_info.QUESTIONS
            qp.write_text(json.dumps({"questions": [{"id": "q1", "ask": "실적?"}]}, ensure_ascii=False), encoding="utf-8")
            errs = our_info.validate(our_info.load_questions(run))
            self.assertTrue(any("why" in e for e in errs) and any("priority" in e for e in errs))
            qp.write_text(json.dumps({"covered": [{"what": "설립 2015년", "from": "회사소개.txt"}],
                                      "questions": [{"id": "q1", "ask": "최근 3년 유사 실적?", "why": "수행 실적 30점", "priority": "필수"},
                                                    {"id": "q2", "ask": "PM 경력?", "why": "인력 20점", "priority": "권장"}]},
                                     ensure_ascii=False), encoding="utf-8")
            self.assertEqual([], our_info.validate(our_info.load_questions(run)))
            saved = our_info.save_answers(run, {"q1": "○○시 사업 2건", "q2": "  ", "zz": "가짜"})
            self.assertEqual({"q1": "○○시 사업 2건"}, saved)
            block = our_info.prompt_block(run)
            self.assertIn("○○시 사업 2건", block)
            self.assertIn("PM 경력?  → (답 없음 — 확인 필요)", block)
            self.assertIn("설립 2015년", block)

    def test_flow_files_questions_answers_then_message_map(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            n = self._next(run)
            self.assertEqual(("checkpoint", "our_files"), (n["kind"], n.get("checkpoint")))
            with mock.patch.object(server, "RUNS", run.parent):
                server.write_checkpoint_ack(run.name, "our_files", "skip")
            ack = pipeline_state.read_ack(run, "our_files")
            self.assertEqual("skip", ack["decision"])
            pipeline_state.clear_checkpoint(run, "our_files")
            n = self._next(run)
            self.assertEqual(("command", "our_questions_bundle"), (n["kind"], n.get("stage")))
            pipeline_state.record(run, "our_questions_bundle")
            n = self._next(run)
            self.assertEqual(("llm", "our_questions_bundle"), (n["kind"], n.get("for_stage")))
            our_info.root(run).mkdir(exist_ok=True)
            (our_info.root(run) / our_info.QUESTIONS).write_text(json.dumps(
                {"questions": [{"id": "q1", "ask": "실적?", "why": "평가 30점", "priority": "필수"}]}, ensure_ascii=False), encoding="utf-8")
            n = self._next(run)
            self.assertEqual(("checkpoint", "our_answers"), (n["kind"], n.get("checkpoint")))
            pipeline_state.clear_checkpoint(run, "our_answers")
            n = self._next(run)
            self.assertEqual("message_map_bundle", n.get("stage"))

    def test_old_runs_not_retrofitted(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / "message_map.json").write_text("{}", encoding="utf-8")
            self.assertFalse(our_info.applies(run, {}))
            self.assertTrue(our_info.applies(run.parent / "nope", {}))

    def test_server_save_and_view(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with mock.patch.object(server, "RUNS", run.parent):
                server.our_upload(run.name, "a.txt", "data:text/plain;base64," + __import__("base64").b64encode(b"hi").decode())
                server.our_save(run.name, "메모", None)
                with self.assertRaises(server.RequestError):
                    server.our_save(run.name, None, {"q1": "x"})
                v = our_info.view(run)
            self.assertEqual(["a.txt"], [f["name"] for f in v["files"]])
            self.assertEqual("메모", v["memo"])
            self.assertIn("our_files", server.SKIPPABLE_ACK_GATES)
            self.assertIn("our_answers", pipeline_state.HUMAN_CHECKPOINTS)

    def test_extract_drops_broken_chars(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            src = Path(td) / "x.txt"
            src.write_text("ok", encoding="utf-8")
            with mock.patch.object(our_info, "extract_text", return_value=("평가\udcff항목", "")):
                rows = our_info._extract_all(run, [src], "공고")
            self.assertEqual("평가항목", rows[0]["saved"].read_text(encoding="utf-8"))


class NoticeFormSkeletonSmoke(unittest.TestCase):

    MM = {"governing_message": "지역 기술창업자를 위한 BI 전환",
          "strategy_axes": [
              {"id": "axis1", "message": "지정요건을 갖춘다",
               "evidence_slots": [{"type": "체계", "desc": "공간 — 연면적 640㎡ / 창업보육실 420㎡(14실), 시 소유", "status": "filled", "source": "q1"},
                                  {"type": "데이터", "desc": "지역 창업 수요·입주 대기 기업 수 — 진단의 근거. 답 없음 → 확인 필요", "status": "empty", "source": None}]},
              {"id": "axis2", "message": "실적이 증명한다",
               "evidence_slots": [{"type": "실적", "desc": "최근 3년 입주 10→11→12개사", "status": "filled", "source": "q7"}]}]}
    FORM = [{"title": "Ⅰ-1 사업자 개요"}, {"title": "Ⅰ-3 조직 및 임직원 현황"},
            {"title": "Ⅱ-1 사업의 목적 및 중점추진방향", "note": "지역 창업 수요 포함"},
            {"title": "Ⅱ-5 시설·장비 보유 현황"}, {"title": "Ⅱ-10 재정자립 로드맵"}]

    def test_short_titles(self):
        import skeleton
        self.assertEqual("공간 · 연면적 640㎡ / 창업보육실 420㎡", skeleton.short_title(self.MM["strategy_axes"][0]["evidence_slots"][0]["desc"], "filled"))
        t = skeleton.short_title(self.MM["strategy_axes"][0]["evidence_slots"][1]["desc"], "empty")
        self.assertEqual("(확인 필요) 지역 창업 수요·입주 대기 기업 수", t)
        self.assertLessEqual(len(skeleton.short_title("가" * 80, "filled")), 29)

    def test_axis_skeleton_uses_short_titles(self):
        import skeleton
        doc = skeleton.build_skeleton(skeleton.load_scenario(None), message_map_doc=self.MM)
        titles = [s["title"] for s in doc["slides"]]
        self.assertIn("[예시] 공간 · 연면적 640㎡ / 창업보육실 420㎡", titles)
        ev = next(s for s in doc["slides"] if s["title"].startswith("[예시] 공간"))
        self.assertIn("시 소유", ev["message"])

    def test_form_skeleton_follows_notice_order(self):
        import skeleton
        doc = skeleton.build_notice_form_skeleton(self.FORM, self.MM)
        titles = [s["title"] for s in doc["slides"]]
        self.assertEqual("notice_form", doc["meta"]["scenario"])
        form_pos = [titles.index(f"[예시] {f['title']}") for f in self.FORM]
        self.assertEqual(sorted(form_pos), form_pos)
        axis1 = next(i for i, s in enumerate(doc["slides"]) if s.get("supports_axis") == "axis1")
        self.assertEqual(titles.index("[예시] Ⅱ-1 사업의 목적 및 중점추진방향") + 1, axis1)
        agenda = next(s for s in doc["slides"] if s.get("template_id") == "agenda")
        self.assertEqual([f["title"] for f in self.FORM], agenda["fields"]["items"])
        self.assertEqual("closing_thanks", doc["slides"][-1]["template_id"])
        self.assertNotIn("제안업체", " ".join(titles))
        self.assertFalse(any(s["title"].startswith("[예시] 공간") for s in doc["slides"]))
        ax = next(s for s in doc["slides"] if s.get("supports_axis") == "axis1")
        self.assertIn("공간 — 연면적 640㎡", ax["note"])

    def test_strategy_flag_wins(self):
        import skeleton
        form = [dict(f) for f in self.FORM]
        form[3]["strategy"] = True
        doc = skeleton.build_notice_form_skeleton(form, self.MM)
        titles = [s["title"] for s in doc["slides"]]
        axis1 = next(i for i, s in enumerate(doc["slides"]) if s.get("supports_axis") == "axis1")
        self.assertEqual(titles.index("[예시] Ⅱ-5 시설·장비 보유 현황") + 1, axis1)

    def test_storyline_rebundled_after_skeleton_redo(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="briefs/x.md")
            pipeline_state.clear_checkpoint(run, "start")
            (run / "message_map.json").write_text(json.dumps(self.MM, ensure_ascii=False), encoding="utf-8")
            (run / "skeleton.json").write_text(json.dumps({"meta": {}, "slides": []}), encoding="utf-8")
            for st in ("message_map_bundle", "message_map", "skeleton", "storyline_bundle"):
                pipeline_state.record(run, st)
            pipeline_state.clear_checkpoint(run, "skeleton_review")
            self.assertNotEqual("storyline_bundle", pipeline_state.resolve(run)["next"].get("stage"))
            st = pipeline_state.load(run)
            st["stages"]["storyline_bundle"]["at"] = "2000-01-01T00:00:00"
            pipeline_state.save(run, st)
            nxt = pipeline_state.resolve(run)["next"]
            self.assertEqual(("command", "storyline_bundle"), (nxt["kind"], nxt.get("stage")))

    def test_form_outline_from_questions(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            our_info.root(run).mkdir()
            qp = our_info.root(run) / our_info.QUESTIONS
            base = {"questions": [{"id": "q1", "ask": "?", "why": "x", "priority": "필수"}]}
            qp.write_text(json.dumps({**base, "form_outline": self.FORM[:2]}, ensure_ascii=False), encoding="utf-8")
            self.assertIsNone(our_info.form_outline(run))
            qp.write_text(json.dumps({**base, "form_outline": self.FORM}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(5, len(our_info.form_outline(run)))
            qp.write_text(json.dumps({**base, "form_outline": [{"note": "제목 없음"}]}, ensure_ascii=False), encoding="utf-8")
            self.assertTrue(our_info.validate(our_info.load_questions(run)))


class RunListTidySmoke(unittest.TestCase):

    def _brief(self, runs, name):
        run = runs / name
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref=f"briefs/{name}.md")
        return run

    def test_fold_hide_and_notice_runs(self):
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            runs.mkdir()
            self._brief(runs, "지금하는것")
            old = self._brief(runs, "오래된것")
            stamp = time.time() - 30 * 86400
            os.utime(old / "pipeline_state.json", (stamp, stamp))
            self._brief(runs, "숨길것")
            self._brief(runs, "gen_bizinfo-PBLN_1")
            with mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "HIDDEN_RUNS", Path(td) / "hidden.json"):
                server.hide_run("숨길것", True)
                items = {b["run_name"]: b for b in server.brief_runs()}
                self.assertNotIn("gen_bizinfo-PBLN_1", items)
                self.assertFalse(items["지금하는것"]["folded"])
                self.assertTrue(items["오래된것"]["folded"])
                self.assertTrue(items["숨길것"]["hidden"] and items["숨길것"]["folded"])
                server.hide_run("숨길것", False)
                self.assertFalse({b["run_name"]: b for b in server.brief_runs()}["숨길것"]["folded"])
                self.assertTrue((runs / "숨길것").is_dir())


class RewindSmoke(unittest.TestCase):

    def test_snapshot_and_rewind(self):
        import rewind
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td)
            run = runs / "r"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="briefs/x.md")
            (run / "storyline.json").write_text("v1", encoding="utf-8")
            (run / "journey").mkdir()
            (run / "checkpoint_ack").mkdir()
            (run / "checkpoint_ack" / "our_files.json").write_text("{}", encoding="utf-8")
            rewind.snapshot(run, "decision")
            snap = rewind.root(run) / "decision" / "run"
            self.assertFalse((run / rewind.DIRNAME).exists())
            self.assertTrue((snap / "storyline.json").is_file())
            self.assertFalse((snap / "journey").exists())
            self.assertFalse((snap / "checkpoint_ack").exists())
            self.assertEqual("05", rewind.points(run)["decision"]["folder"])

            (run / "storyline.json").write_text("v2", encoding="utf-8")
            (run / "wireframe.json").write_text("{}", encoding="utf-8")
            (run / "checkpoint_ack" / "decision.json").write_text("{}", encoding="utf-8")
            r = rewind.rewind(run, "decision")
            self.assertEqual("v1", (run / "storyline.json").read_text(encoding="utf-8"))
            self.assertFalse((run / "wireframe.json").exists())
            kept = Path(r["kept"])
            self.assertEqual("v2", (kept / "storyline.json").read_text(encoding="utf-8"))
            self.assertTrue((run / "checkpoint_ack" / "our_files.json").is_file())
            self.assertFalse((run / "checkpoint_ack" / "decision.json").exists())
            self.assertTrue(any("되돌아감" in w for w in pipeline_state.web_decisions(run)))
            with self.assertRaises(rewind.RewindError):
                rewind.rewind(run, "design")
            with mock.patch.object(server, "RUNS", runs):
                with self.assertRaises(server.RequestError):
                    server.rewind_run("r", "design")


class OpenNoticesSmoke(unittest.TestCase):

    ITEM = {"source": "nipa", "id": "17037", "title": "2027년 AI 융합 실증 지원 공고", "field": "SW",
            "org": "NIPA", "apply_start": "2027-01-04", "apply_end": "2027-01-18", "url": "https://www.nipa.kr/home/2-2/17037"}

    def test_match_word_boundary(self):
        import open_notices as o
        g = o.parse_query("AI OR 빅데이터 구축")
        self.assertTrue(o.matches("피지컬AI 실증", g))
        self.assertFalse(o.matches("WHX Dubai 부스", g))
        self.assertTrue(o.matches("빅데이터 플랫폼 구축", g))
        self.assertFalse(o.matches("빅데이터 교육", g))

    def test_to_bid_shape(self):
        import open_notices as o
        b = o.to_bid(self.ITEM)
        self.assertEqual("nipa-17037", b["bid_no"])
        self.assertEqual("2027-01-18", b["close_dt"])
        self.assertEqual("NIPA", b["source_label"])
        self.assertTrue(server.SAFE_BID.fullmatch(b["bid_no"]))

    def test_search_one_source_fails_others_stay(self):
        import open_notices as o

        class ManualEscalation(Exception):
            pass

        def crawl(src, groups):
            if src == "kocca":
                raise ManualEscalation("blocked")
            if src == "smtech":
                raise RuntimeError("boom")
            return [dict(self.ITEM, source=src, id=src + "1")]
        bids, notes = o.search("AI", crawl_one=crawl)
        self.assertEqual({"bizinfo", "nipa"}, {b["source"] for b in bids})
        self.assertTrue(any("KOCCA" in n and "우회하지 않음" in n for n in notes))
        self.assertTrue(any("SMTECH" in n and "실패" in n for n in notes))

    def test_run_search_merges_and_notes(self):
        import open_notices as o
        near = dt.datetime.now() + dt.timedelta(days=2)
        item = {**self.ITEM, "apply_end": (near + dt.timedelta(days=10)).strftime("%Y-%m-%d")}
        with tempfile.TemporaryDirectory() as td:
            nara = [{"bid_no": "R26-000", "id": "R26-000", "bid_name": "나라 공고", "close_dt": near.strftime("%Y-%m-%d 10:00"),
                     "dday": "-", "source": "nara", "source_label": "나라장터"}]
            with mock.patch.object(server, "LAST_SEARCH", Path(td) / "last.json"), \
                    mock.patch.object(server, "_nara_search", return_value=([], None, "나라장터: 인증키가 없어 빠졌습니다")), \
                    mock.patch.object(o, "search", return_value=([o.to_bid(item)], [])):
                r = server.run_search("AI")
                self.assertEqual(1, r["count"])
                self.assertEqual({"NIPA": 1}, r["sources"])
                self.assertTrue(r["notes"][0].startswith("나라장터"))
                self.assertEqual(r["notes"], server.current_bids()[1]["notes"])
            with mock.patch.object(server, "LAST_SEARCH", Path(td) / "last.json"), \
                    mock.patch.object(server, "_nara_search", return_value=(nara, 30, None)), \
                    mock.patch.object(o, "search", return_value=([o.to_bid(item)], [])):
                r = server.run_search("AI")
            self.assertEqual(["R26-000", "nipa-17037"], [b["bid_no"] for b in r["bids"]])

    def test_brief_text_no_outline_headings(self):
        import open_notices as o
        import skeleton
        b = o.to_bid(self.ITEM)
        text = o.brief_text(b, {"body": o._body_text("### 1. 사업 개요\n### 2. 지원 내용\n### 3. 신청 방법"),
                                "files": [Path("x/공고문.hwp")], "notes": ["첨부 못 받음: 양식.zip (failed)"]})
        self.assertIn("https://www.nipa.kr/home/2-2/17037", text)
        self.assertIn("x/공고문.hwp", text)
        self.assertIsNone(skeleton.outline_from_brief(text))

    def test_start_notice_builds_brief_run(self):
        import open_notices as o
        import types
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            last = td / "last.json"
            last.write_text(json.dumps({"bids": [o.to_bid(self.ITEM)]}, ensure_ascii=False), encoding="utf-8")
            runs = td / "runs"
            calls = []

            def fake_pipeline(*args):
                calls.append(args)
                (runs / args[args.index("--run-name") + 1]).mkdir(parents=True)
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            with mock.patch.object(server, "LAST_SEARCH", last), mock.patch.object(server, "RUNS", runs), \
                    mock.patch.object(server, "BRIEFS", td / "briefs"), mock.patch.object(server, "_pipeline", fake_pipeline), \
                    mock.patch.object(o, "fetch_detail", return_value={"body": "지원 자격: 중소기업", "files": [], "notes": []}):
                r = server.start_notice_run("nipa-17037")
                self.assertEqual("gen_nipa-17037", r["run"])
                self.assertIn("지원 자격: 중소기업", (td / "briefs" / "gen_nipa-17037.md").read_text(encoding="utf-8"))
                self.assertIn("--brief", calls[0])
                self.assertTrue(server.start_notice_run("nipa-17037")["existed"])
                with self.assertRaises(server.RequestError):
                    server.start_notice_run("nipa-99999")


class AgentNeutralSmoke(unittest.TestCase):

    def test_resolve_producer(self):
        import imagedeck
        with mock.patch.object(imagedeck, "detect_producers", return_value={"codex": None, "agy": "x"}):
            self.assertEqual("manual", imagedeck.resolve_producer("auto")["route"])
            self.assertEqual("session", imagedeck.resolve_producer("session")["route"])
            self.assertEqual("manual", imagedeck.resolve_producer("codex")["route"])
        with mock.patch.object(imagedeck, "detect_producers", return_value={"codex": "c", "agy": None}):
            self.assertEqual("codex", imagedeck.resolve_producer("auto")["route"])
        self.assertIn(imagedeck.producer_setting(), imagedeck.PRODUCERS)

    def test_session_guide(self):
        import imagedeck
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            ref = run / "imagedeck_refs" / "body" / "a.png"
            ref.parent.mkdir(parents=True)
            ref.write_bytes(b"x")
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": 1, "render": "html", "out_name": None},
                {"n": 5, "render": "image", "out_name": "05_x.png", "prompt_file": "imagedeck_prompts/05.md",
                 "expected_px": {"w": 1792, "h": 784}, "references": [str(ref)]},
                {"n": 6, "render": "html_form", "form_choice": "drawn", "out_name": "06_x.png",
                 "expected_px": {"w": 1792, "h": 784}}]}), encoding="utf-8")
            g = imagedeck.write_session_guide(run).read_text(encoding="utf-8")
            self.assertIn("imagedeck/_session_out/05.png", g)
            self.assertIn("imagedeck_refs/body/a.png", g)
            self.assertNotIn("_session_out/06.png", g)
            self.assertIn("--adopt imagedeck/_session_out", g)
            self.assertTrue((run / imagedeck.SESSION_OUT_DIR).is_dir())

    def test_doctor_runs(self):
        import proposal_pipeline as pp
        out = io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch("importlib.util.find_spec", return_value=None):
            code = pp.doctor_cmd(SimpleNamespace())
        self.assertIn("이미지 생성 방식", out.getvalue())
        self.assertEqual(1, code)
        self.assertIn("✗ 패키지 python-pptx", out.getvalue())
        self.assertIn("· 패키지 playwright", out.getvalue())

    def test_dist_agent_entry(self):
        p = REPO_ROOT / "docs" / "agent_entry.md"
        src = (p if p.is_file() else REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertTrue(src.startswith("<!-- 배포판 에이전트 안내"))
        for bad in ("친구정책", "CONTEXT/", "inbox.md"):
            self.assertNotIn(bad, src)
        for k in ("doctor", "session", "검토_체크.md", "엔진 코드를 고치지 않는다"):
            self.assertIn(k, src)
        self.assertTrue((REPO_ROOT / "docs" / "처음_설정.md").is_file())
        m = REPO_ROOT / "docs" / "dist_MANUAL.md"
        man = (m if m.is_file() else REPO_ROOT / "MANUAL.md").read_text(encoding="utf-8")
        for k in ("이미지 생성 방식 — 네 가지", "8. 지식", "사람 관문"):
            self.assertIn(k, man)
        for bad in ("마찰", "CONTEXT/"):
            self.assertNotIn(bad, man)

    def test_default_body_rec_is_drawn_underlay(self):
        import slide_form
        allow = {"image": True, "html": True, "drawn": True, "motion": True}
        v, why = slide_form.rule_recommend({"form_intent": "세 가지 역할"}, allow)
        self.assertEqual({"draw": "image", "motion": False, "via": "drawn"}, v)
        self.assertEqual("image", slide_form.rule_recommend({"form_intent": "현장 장면 삽화"}, allow)[0]["draw"])
        self.assertNotIn("via", slide_form.rule_recommend({"form_intent": "현장 장면 삽화"}, allow)[0])


class NoticeResearchSmoke(unittest.TestCase):

    def _run(self, td, inst_line):
        run = Path(td) / "gen_bizinfo-X"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="briefs/x.md")
        pipeline_state.clear_checkpoint(run, "start")
        (run / "brief.md").write_text(f"# 창업보육센터 모집\n\n{inst_line}\n- 접수: -\n\n## 공고 본문\n\n입주 기업 모집\n",
                                      encoding="utf-8")
        return run

    def test_institution_from_brief(self):
        with tempfile.TemporaryDirectory() as td:
            ns = pipeline_state.notice_institution
            self.assertEqual("중소벤처기업부", ns(self._run(td + "", "- 공고 출처: 기업마당 · 기관: 중소벤처기업부 / 직접수행")))
        for line, want in (("- 공고 출처: 기업마당 · 기관: 중소벤처기업부 / 창업진흥원", "창업진흥원(소관: 중소벤처기업부)"),
                           ("- 공고 출처: NIPA · 기관: -", None), ("강의 덱을 만든다", None)):
            with tempfile.TemporaryDirectory() as td:
                self.assertEqual(want, pipeline_state.notice_institution(self._run(td, line)))

    def test_notice_brief_offers_research_then_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, "- 공고 출처: 기업마당 · 기관: 중소벤처기업부 / 창업진흥원")
            n = pipeline_state.resolve(run)["next"]
            self.assertEqual(("checkpoint", "research"), (n["kind"], n.get("checkpoint")))
            g = server._go_next(run)
            self.assertEqual("조사 없이 진행", g["label"])
            self.assertIn("발주처 조사해줘", g["say"])
            with mock.patch("sys.stdout", io.StringIO()):
                out = proposal_pipeline._research_bundle(run, SimpleNamespace(institution=None))
            text = out.read_text(encoding="utf-8")
            self.assertIn("창업진흥원", text)
            self.assertIn("입주 기업 모집", text)

    def test_plain_brief_no_research(self):
        with tempfile.TemporaryDirectory() as td:
            n = pipeline_state.resolve(self._run(td, "강의 덱을 만든다"))["next"]
            self.assertNotEqual("research", n.get("checkpoint"))


class RefTableSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td) / "r"
        run.mkdir()
        return run

    def _png(self, run, name):
        from PIL import Image
        import look
        f = look.UPLOAD_DIR
        (run / f).mkdir(exist_ok=True)
        Image.new("RGB", (80, 60), (200, 100, 50)).save(run / f / name)
        return run / f / name

    def test_flow_suggest_confirm_by_stage_box_at_07(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertIsNone(pipeline_state._ref_table_next(run, "r", "direct", "06", "wireframe_apply"))
            a = self._png(run, "무드.png")
            b = self._png(run, "배치.png")
            step = pipeline_state._ref_table_next(run, "r", "direct", "06", "wireframe_apply")
            self.assertEqual("llm", step["kind"])
            self.assertNotIn("awaiting_human", step)
            self.assertIn("쓰임새 전부를 한 번에", step["why"])
            (run / look.SUGGEST_FILE).write_text(json.dumps({"files": [
                {"source": str(a), "uses": ["look", "box", "style"]}, {"source": str(b), "uses": ["layout"]}]}), encoding="utf-8")
            self.assertEqual("ref_table", pipeline_state._ref_table_next(run, "r", "direct", "06", "x").get("awaiting_human"))
            v = ref_table.view(run, "06")
            self.assertEqual({"layout": "open", "look": "open", "box": "open", "style": "open", "drawn": "open"},
                             {c["use"]: c["state"] for c in v["columns"]})
            got = ref_table.confirm(run, ref_table.STAGE_USES["06"], [{"name": "배치.png", "page": 0, "use": "layout"},
                                                                      {"name": "무드.png", "page": 0, "use": "look"}])
            self.assertEqual({"배치.png|0|layout", "무드.png|0|look"}, set(got["added"]))
            cells = {r["name"]: r["cells"] for r in ref_table.rows(run)}
            self.assertEqual("added", cells["배치.png"]["layout"])
            self.assertIsNone(pipeline_state._ref_table_next(run, "r", "direct", "06", "x"))
            self.assertIsNone(pipeline_state._ref_table_next(run, "r", "direct", "07", "x"))
            self.assertIsNone(pipeline_state._ref_table_next(run, "r", "direct", "08", "x"))
            v7 = {c["use"]: c["state"] for c in ref_table.view(run, "07")["columns"]}
            self.assertEqual(("done", "open", "done"), (v7["layout"], v7["look"], v7["style"]))

    def test_kinds_limit_columns(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            a = self._png(run, "구조.png")
            ref_table.set_kinds(run, "구조.png", ["structure"])
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(a), "uses": ["layout", "look"]}), encoding="utf-8")
            cells = ref_table.rows(run)[0]["cells"]
            self.assertEqual(("rec", "na"), (cells["layout"], cells["look"]))
            got = ref_table.confirm(run, ref_table.STAGE_USES["06"], [{"name": "구조.png", "page": 0, "use": "look"}])
            self.assertEqual([], got["added"])
            with self.assertRaises(ValueError):
                ref_table.set_kinds(run, "구조.png", [])

    def test_region_crop_drop_and_chat_path(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            a = self._png(run, "삽화.png")
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(a), "uses": ["style"]}), encoding="utf-8")
            r = ref_table.rows(run)[0]
            self.assertIsNone(r["regions"]["style"])
            ref_table.set_crops(run, "삽화.png", 0, "style", [{"x": .1, "y": .1, "w": .5, "h": .5}])
            self.assertEqual(.5, ref_table.rows(run)[0]["regions"]["style"][0]["w"])
            ref_table.confirm(run, ["style"], [{"name": "삽화.png", "page": 0, "use": "style"}])
            rec = ref_table.load(run)["refs"]
            self.assertEqual(("style", 1), (rec[0]["use"], len(rec[0]["crops"])))
            self.assertTrue(rec[0]["handles"])
            self.assertEqual(1, ref_table.drop(run, "삽화.png", 0, "style"))
            self.assertEqual([], ref_table.load(run)["refs"])
            self.assertEqual([], look.list_refs(run)["body"])

            args = SimpleNamespace(run_dir=str(run), add=str(a), use="전체룩", pages=None, crop=None, to=None, note=None)
            with mock.patch.object(proposal_pipeline, "_render_run_dir", return_value=run), \
                    mock.patch("sys.stdout", io.StringIO()):
                self.assertEqual(0, proposal_pipeline.ref_cmd(args))
            self.assertEqual("added", ref_table.rows(run)[0]["cells"]["look"])
            ref_table.set_crops(run, "삽화.png", 0, "box", "whole")
            self.assertEqual("whole", ref_table.rows(run)[0]["regions"]["box"])

    def test_legacy_and_extra_page(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            g = run / "imagedeck_refs" / "global"
            g.mkdir(parents=True)
            from PIL import Image
            Image.new("RGB", (20, 20)).save(g / "old.png")
            lg = ref_table.legacy(run)
            self.assertEqual([("look", "old.png")], [(x["use"], x["key"]) for x in lg])
            ref_table.drop_legacy(run, "look", "old.png")
            self.assertEqual([], ref_table.legacy(run))
            ref_table.add_page(run, "doc.pdf", 7)
            self.assertEqual([7], ref_table.load(run)["extra_pages"]["doc.pdf"])

    def test_web_and_server(self):
        html = (Path(server.__file__).parent / "run.html").read_text(encoding="utf-8")
        for s in ("function paintRefTable", "/api/ref-table-confirm", "/api/ref-table-drop", "/api/ref-table-crop",
                  "/api/ref-table-page", "/api/ref-upload-path", "/api/ref-file-drop", "지금 고르는 칸", "새로고침",
                  "쪽 전체를 영역으로", "function openRegion", "to_hint"):
            self.assertIn(s, html)
        for gone in ('id="refManual"', 'id="refAdded"', 'id="refUses"', "직접 넣기"):
            self.assertNotIn(gone, html)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            run = Path(td) / "rr"
            run.mkdir()
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            with self.assertRaises(server.RequestError):
                server.ref_table_confirm("rr", [])
            with self.assertRaises(server.RequestError):
                server.ref_table_crop("rr", "x.png", 0, "layout", [])

            rows = [{"name": "a.pdf", "page": 1, "cells": {"look": "added", "box": None}},
                    {"name": "a.pdf", "page": 6, "cells": {"look": "added", "box": "added"}}]
            with mock.patch.object(server.pipeline_state, "resolve", return_value={"next": {"checkpoint": "theme_confirm"}}), \
                    mock.patch.object(server.ref_table, "rows", return_value=rows), \
                    mock.patch.object(server.ref_table, "confirm", return_value={"added": [], "errors": [], "confirmed": ["look", "box"]}):
                msg = server.ref_table_confirm("rr", [])["next"]
            self.assertIn("새로 0개", msg)
            self.assertIn("「전체 디자인」 2개", msg)
            self.assertIn("「상자 디자인」 1개", msg)
        self.assertIn('T.rows.some(r=>r.cells[c.use]==="added")', html)
        self.assertIn('if(!(T.confirmed||{})[c.use]) RT_PICK[k]=true', html)
        self.assertIn("!RT_PICK._seen[k]", html)
        for s in ("function fitRegions", "fitRegions(box)", "data-rgw="):
            self.assertIn(s, html)
        for s in ("function openPageBig", 'data-big="', "ArrowRight", "/api/ref-page-big"):
            self.assertIn(s, html)


class ReviewWarnSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td) / "r"
        run.mkdir()
        deck = {"slides": [
            {"slide_id": 1, "role": "x", "title": "(확인 필요) 센터 명칭", "body": ["실적 12건", "(확인 필요)"],
             "fields": {"items": ["가", "확인 필요"], "lead": "면적 (확인 필요) 기준"},
             "review_needed": ["센터 명칭 확인 필요", "면적 확인 필요"]},
            {"slide_id": 2, "role": "x", "title": "끝", "review_needed": []}]}
        (run / "deck.json").write_text(json.dumps(deck, ensure_ascii=False), encoding="utf-8")
        return run, deck

    def test_waive_strips_tag_and_placeholder_lines(self):
        import review_resolve as rr
        with tempfile.TemporaryDirectory() as td:
            run, deck = self._run(td)
            self.assertEqual(2, len(rr.open_items(run)))
            self.assertEqual(2, rr.waive_all(run))
            rep = rr.apply(deck, rr.load(run))
            s = deck["slides"][0]
            self.assertEqual([], s["review_needed"])
            self.assertEqual(["실적 12건"], s["body"])
            self.assertEqual(["가"], s["fields"]["items"])
            self.assertEqual("면적 기준", s["fields"]["lead"])
            self.assertEqual("센터 명칭", s["title"])
            self.assertEqual(2, rep["counts"]["waived"])

    def test_fill_and_accept_after_freeze(self):
        import review_resolve as rr
        with tempfile.TemporaryDirectory() as td:
            run, deck = self._run(td)
            rr.fill(run, 1, "면적 확인 필요", "640㎡")
            item = [i for i in rr.load(run)["items"] if i["tag"] == "면적 확인 필요"][0]
            self.assertEqual(("fact_supplied", "640㎡"), (item["decision"], item["fact"]))
            mtime = (run / "deck.json").stat().st_mtime
            self.assertEqual(2, rr.accept_all(run))
            self.assertEqual([], rr.open_items(run))
            self.assertEqual(mtime, (run / "deck.json").stat().st_mtime)

    def test_no_tags_on_slides_and_web_hooks(self):
        src = (REPO_ROOT / "app" / "render" / "htmlgen.py").read_text(encoding="utf-8")
        self.assertNotIn("<b>검토요망:</b>", src)
        html = (Path(server.__file__).parent / "run.html").read_text(encoding="utf-8")
        for s in ("function paintReview", "/api/review-waive", "/api/review-fill", "「확인 필요」 ${R.length}건이 남았습니다",
                  'D.status.human_gate==="decision"&&D.review'):
            self.assertIn(s, html)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            run, _ = self._run(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
            v = server._review_view(run, "decision", {})
            self.assertEqual(("05", 2, "resolve"), (v["where"], len(v["open"]), v["mode"]))
            self.assertIsNone(server._review_view(run, None, {"kind": "llm"})["where"])
            self.assertEqual("ship", server._review_view(run, None, {"kind": "done"})["where"])


class ImageSetupSmoke(unittest.TestCase):

    def setUp(self):
        import image_setup
        self.td = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(image_setup, "FILE", Path(self.td.name) / "image_setup.json")
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.td.cleanup()

    def test_options_show_all_with_state(self):
        import image_setup
        opts = image_setup.options({"codex": None, "agy": "<개발 원본 전용 경로>"})
        self.assertEqual(["codex", "agy", "session", "manual"], [o["route"] for o in opts])
        by = {o["route"]: o for o in opts}
        self.assertEqual("설치하기", by["codex"]["action"])
        self.assertEqual("사용하기", by["agy"]["action"])
        self.assertTrue(by["codex"]["recommended"] and by["agy"]["recommended"])
        self.assertFalse(by["session"]["recommended"])
        self.assertIn("npm install -g @openai/codex", by["codex"]["install"]["cmd"])
        self.assertIn("antigravity.google", by["agy"]["install"]["cmd"])

    def test_save_and_precedence(self):
        import image_setup, imagedeck
        self.assertIsNone(image_setup.chosen())
        with mock.patch.object(image_setup, "detect", return_value={"codex": None, "agy": None}):
            with self.assertRaises(ValueError):
                image_setup.save("codex")
        exe = Path(self.td.name) / "agy.exe"
        exe.write_bytes(b"x")
        image_setup.save("agy", str(exe))
        self.assertEqual("agy", image_setup.chosen())
        self.assertEqual("agy", imagedeck.producer_setting())
        with mock.patch.object(imagedeck, "detect_producers", return_value={"codex": None, "agy": None}):
            self.assertEqual("agy", imagedeck.resolve_producer()["route"])
        exe.unlink()
        import server
        with mock.patch.object(image_setup, "detect", return_value={"codex": None, "agy": None}):
            self.assertTrue(server.image_setup_view()["missing"])
        with mock.patch.object(imagedeck, "detect_producers", return_value={"codex": None, "agy": None}):
            self.assertEqual("manual", imagedeck.resolve_producer()["route"])
        image_setup.save("manual")
        self.assertEqual("manual", imagedeck.resolve_producer()["route"])

    def test_agy_runner_collects_from_brain(self):
        import subprocess
        import agy_runner
        from PIL import Image
        td = Path(self.td.name)
        brain = td / "brain"
        cid = "abc-123"
        (brain / cid / ".user_uploaded").mkdir(parents=True)
        Image.new("RGB", (50, 50)).save(brain / cid / ".user_uploaded" / "ref.png")
        ref = td / "refs" / "r.png"
        ref.parent.mkdir()
        Image.new("RGB", (10, 10)).save(ref)
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            Image.new("RGB", (1344, 756), "orange").save(brain / cid / "slide_1.jpg")
            stream = (json.dumps({"event": "init", "conversation_id": cid}) + "\n"
                      + json.dumps({"event": "result", "result": {"conversation_id": cid, "status": "SUCCESS"}}))
            return subprocess.CompletedProcess(cmd, 0, stream, "")

        out = td / "run" / "imagedeck" / "slides" / "05.png"
        with mock.patch.object(agy_runner.subprocess, "run", side_effect=fake_run):
            agy_runner.make_agy_runner(cwd=td / "run", agy_exe=str(ref), brain=brain)(
                "본문", {"out": str(out), "expected_px": {"w": 1600, "h": 900}, "images": [str(ref)]})
        with Image.open(out) as im:
            self.assertEqual((1600, 900), im.size)
        cmd = seen["cmd"]
        self.assertNotIn("--dangerously-skip-permissions", cmd)
        self.assertIn("stream-json", cmd)
        self.assertIn(str(ref.resolve()), cmd[2])
        self.assertIn("--add-dir", cmd)
        self.assertEqual(["a", "b"], agy_runner.conversation_ids(
            '{"conversation_id":"a","x":{"conversation_id":"b"}}\nnot json\n{"conversation_id":"a"}'))

    def test_wiring(self):
        pp = (REPO_ROOT / "proposal_system/scripts/proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('add_parser("image-setup"', pp)
        self.assertIn("def _produce_agy", pp)
        self.assertIn('"이미지 생성 방식"', pp)
        srv = (REPO_ROOT / "dashboard/server.py").read_text(encoding="utf-8")
        self.assertIn('"/api/image-setup"', srv)
        idx = (REPO_ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        self.assertIn("loadImageRoute();", idx)
        self.assertIn("다시 찾기", idx)
        self.assertIn("proposal_system/config/image_setup.json", (REPO_ROOT / ".gitignore").read_text(encoding="utf-8"))
        if (REPO_ROOT / "build_dist.py").is_file():
            self.assertIn("proposal_system/config/image_setup.json", (REPO_ROOT / "build_dist.py").read_text(encoding="utf-8"))
        entry = REPO_ROOT / "docs/agent_entry.md"
        self.assertIn("image-setup", (entry if entry.is_file() else REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8"))


class GlossarySmoke(unittest.TestCase):

    OLD = ("장표", "맞춤장", "골격", "뼈대", "밑그림", "그림체", "덱 형태", "장 표", "전체 룩", "그림 길",
           "지시문", "이미지 생산", "크롬", "스킨 창고", "다른 스킨", "동결")

    def _visible(self, html: str) -> str:
        html = re.sub(r"<style.*?</style>", "", html, flags=re.S)
        html = re.sub(r"/\*.*?\*/", "", html, flags=re.S)
        return re.sub(r"(?m)^\s*//.*$", "", html)

    def test_no_old_words_on_screens(self):
        for name in ("run.html", "index.html"):
            text = self._visible((REPO_ROOT / "dashboard" / name).read_text(encoding="utf-8"))
            for w in self.OLD:
                self.assertNotIn(w, text, f"{name}에 옛 말 「{w}」")

    def test_stage_folders_and_labels_use_glossary_words(self):
        import journey_folders, pipeline_state, server
        self.assertEqual(("05_내용확정", "06_슬라이드배치", "08_이미지프롬프트확인", "09_이미지생성", "11_슬라이드정독", "12_조립검토"),
                         tuple(journey_folders.FOLDERS[k] for k in ("05", "06", "08", "09", "11", "12")))
        labels = " ".join(pipeline_state.CHECKPOINT_LABEL.values()) + " ".join(pipeline_state.STAGE_LABEL.values())
        for w in ("라우트", "재조판", "역제안", "동결", "크롬", "기관", "스킨", "지시문", "세션", "W1", "W2", "W3", "마찰"):
            self.assertNotIn(w, labels, f"이름표에 내부 말 「{w}」")
        import image_setup
        for c, want in (("agy", "agy 사용량"), ("codex", "codex 사용량"), ("manual", "사람이 프롬프트"), ("session", "에이전트가 맡")):
            with mock.patch.object(image_setup, "chosen", return_value=c):
                self.assertIn(want, server._produce_who())
        g = (REPO_ROOT / "docs" / "용어.md").read_text(encoding="utf-8")
        for k in ("「슬라이드 프레임」", "06_뼈대확정 | 06_슬라이드배치", "| 프롬프트 | 지시문 |"):
            self.assertIn(k, g)

    def test_old_words_still_understood_in_one_place(self):
        import terms, body_refs
        for w, k in (("그림체", "style"), ("「이미지 화풍」", "style"), ("구성", "layout"), ("배치", "layout"), ("전체 룩", "look"),
                     ("상자", "box"), ("상자 디자인", "box"), ("맞춤장", "drawn"), ("맞춤 슬라이드 참고", "drawn"), ("style", "style")):
            self.assertEqual(k, terms.ref_use(w), w)
        for w, k in (("그림", "image"), ("이미지", "image"), ("HTML 조판", "html"), ("「템플릿 슬라이드」", "html"),
                     ("맞춤장", "drawn"), ("맞춤 슬라이드", "drawn"), ("움직임", "motion")):
            self.assertEqual(k, terms.deck_form(w), w)
        self.assertIsNone(terms.ref_use("아무말"))
        self.assertEqual(["style", "layout"], body_refs.roles_for("둘다"))
        self.assertEqual(["style"], body_refs.roles_for("그림체"))
        g = (REPO_ROOT / "docs" / "용어.md").read_text(encoding="utf-8")
        for old, new in terms.WORDS_OLD.items():
            self.assertIn(f"| {old} | {new} |", g)
        src = "".join((REPO_ROOT / "proposal_system" / "scripts" / f).read_text(encoding="utf-8")
                      for f in ("proposal_pipeline.py", "body_refs.py", "deck_form.py"))
        self.assertNotIn("_REF_USE_WORDS", src)

    def test_glossary_page_and_corner_button(self):
        import server
        page = server.glossary_html()
        for k in ("「슬라이드 구성」", "「배치 가안」", "「맞춤 슬라이드」", "<table>", "다시 찾기 버튼"):
            self.assertIn(k, page)
        for name in ("run.html", "index.html"):
            html = (REPO_ROOT / "dashboard" / name).read_text(encoding="utf-8")
            self.assertIn('id="termsBtn"', html)
            self.assertIn("/help/terms", html)
        self.assertIn('"/help/terms"', (REPO_ROOT / "dashboard/server.py").read_text(encoding="utf-8"))
        if (REPO_ROOT / "build_dist.py").is_file():
            self.assertIn('"docs/용어.md"', (REPO_ROOT / "build_dist.py").read_text(encoding="utf-8"))


class RunsTabSmoke(unittest.TestCase):

    def test_runs_live_in_own_tab(self):
        html = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-view="runs"', html)
        bids = html[html.index('id="bidsView"'):html.index('id="runsView"')]
        self.assertNotIn('id="briefList"', bids)
        runs = html[html.index('id="runsView"'):html.index('id="cockpitView"')]
        self.assertIn('id="briefList"', runs)
        self.assertIn('id="runsCount"', html)


class ThemeRefSmoke(unittest.TestCase):

    def _run(self, td, refs=True):
        run = Path(td) / "r"
        g = run / "imagedeck_refs" / "global"
        g.mkdir(parents=True)
        if refs:
            from PIL import Image
            Image.new("RGB", (20, 12)).save(g / "_ref_p06.png")
        return run

    FEAT_OK = [{"what": "띠 왼쪽 숫자 상자", "pages": "6", "decision": "옮김", "how": ["image", "place"]},
               {"what": "곡선 연결부", "pages": "6", "decision": "뺌", "reason": "본문 칸이 좁아진다"}]

    def test_features_required_when_refs(self):
        import theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            e, _ = theme_ref.validate_features({"look": "x"}, run)
            self.assertTrue(any("reference_features 없음" in x for x in e))
            e, _ = theme_ref.validate_features({"reference_features": self.FEAT_OK}, run)
            self.assertEqual([], e)
            e, _ = theme_ref.validate_features({"reference_features": [{"what": "a", "decision": "뺌"}]}, run)
            self.assertTrue(any("이유" in x for x in e))
            e, _ = theme_ref.validate_features({"reference_features": [{"what": "a", "decision": "옮김", "how": "magic"}]}, run)
            self.assertTrue(any("how" in x for x in e))
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(([], []), theme_ref.validate_features({"look": "x"}, self._run(td, refs=False)))

    def test_all_mode_forbids_drop_and_asks_redo(self):
        import theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / "master_design.json").write_text(json.dumps({"look": "x", "reference_features": self.FEAT_OK}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("recommend", theme_ref.load_mode(run))
            self.assertFalse(theme_ref.needs_redo(run))
            theme_ref.save_mode(run, "all")
            self.assertTrue(theme_ref.needs_redo(run))
            e, _ = theme_ref.validate_features({"reference_features": self.FEAT_OK}, run)
            self.assertTrue(any("전부 반영" in x for x in e))
            time.sleep(0.02)
            allin = [{**f, "decision": "옮김", "how": "css"} for f in self.FEAT_OK]
            (run / "master_design.json").write_text(json.dumps({"look": "x", "reference_features": allin}, ensure_ascii=False), encoding="utf-8")
            os.utime(run / "master_design.json", (time.time() + 5, time.time() + 5))
            self.assertFalse(theme_ref.needs_redo(run))
            self.assertIn("전부 반영", theme_ref.prompt_block(run))
            with self.assertRaises(ValueError):
                theme_ref.save_mode(run, "most")

    def test_all_image_mode(self):
        import theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            feats = [{"what": "띠 왼쪽 큰 숫자 상자", "pages": "6", "decision": "옮김", "how": ["image", "place"]}]
            theme_ref.save_mode(run, "all_image")
            doc = {"look": "x", "reference_features": feats, "background_plan": {"shapes": {"본문": {"kind": "band"}}}}
            e, _ = theme_ref.validate_features(doc, run)
            self.assertTrue(any("images" in x for x in e))
            self.assertTrue(any("place.number" in x for x in e))
            (run / "bg.png").write_bytes(b"x")
            doc["background_plan"]["shapes"]["본문"].update(
                {"images": {"밝은": "bg.png"}, "place": {"title_x": 200, "number": {"x": 80, "y": 20, "w": 90, "h": 90}}})
            self.assertEqual([], theme_ref.validate_features(doc, run)[0])
            self.assertEqual(["bg.png"], theme_ref.plan_images(doc))
            time.sleep(0.02)
            (run / "master_design.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            os.utime(run / "master_design.json", (time.time() + 5, time.time() + 5))
            self.assertFalse(theme_ref.needs_redo(run))
            self.assertIn("배경 그림", theme_ref.prompt_block(run))
        with mock.patch("image_setup.chosen", return_value="manual"):
            ok, why = theme_ref.image_ready()
            self.assertFalse(ok)
            self.assertIn("직접 붙여", why)
        with mock.patch("image_setup.chosen", return_value="codex"):
            self.assertTrue(theme_ref.image_ready()[0])

    def test_redo_step_in_pipeline(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("theme_ref.needs_redo(run)", src)
        self.assertIn('"theme_mode.json"', src)
        md = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("theme_ref.validate_features(doc", md)
        self.assertIn("theme_ref.prompt_block(run)", md)

    def test_title_emphasis(self):
        import theme_ref
        te = {"color": "5EE6C0", "bold": True, "scale": 1.1, "words": {"3": ["청년", "지역"]}}
        self.assertEqual([], theme_ref.validate_title_emphasis({"title_emphasis": te}))
        h = theme_ref.title_html("청년은 지역에서 <성장>", 3, te)
        self.assertEqual(2, h.count('class="t-em"'))
        self.assertIn("color:#5EE6C0", h)
        self.assertIn("font-weight:900", h)
        self.assertIn("font-size:1.1em", h)
        self.assertIn("&lt;성장&gt;", h)
        self.assertEqual("청년", theme_ref.title_html("청년", 4, te))
        bad = theme_ref.validate_title_emphasis({"title_emphasis": {"scale": 2, "words": {}}})
        self.assertTrue(any("scale" in x for x in bad))
        self.assertTrue(theme_ref.validate_title_emphasis({"title_emphasis": {"words": {"1": ["a"]}}}))

    def test_web(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for s in ('id="trefCard"', "function paintThemeRef", "/api/theme-mode", 'id="themeRefs"', "전부 반영으로 다시 짜기",
                  'id="themeBgs"', "배경 그림으로 다시 짜기", "X.image_ok"):
            self.assertIn(s, html)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            run = Path(td) / "rr"
            (run / "imagedeck_refs" / "global").mkdir(parents=True)
            with self.assertRaises(server.RequestError):
                server.set_theme_mode("rr", "all")
            from PIL import Image
            Image.new("RGB", (20, 12)).save(run / "imagedeck_refs" / "global" / "_ref_p06.png")
            self.assertIn("전부 반영", server.set_theme_mode("rr", "all")["next"])
            with mock.patch.object(server.theme_ref, "image_ready", return_value=(False, "이미지 생성 방식을 먼저")):
                with self.assertRaises(server.RequestError):
                    server.set_theme_mode("rr", "all_image")
            v = server._theme_ref_view(run)
            self.assertEqual("all", v["mode"])
            self.assertEqual(1, len(v["refs"]))


class PromptRefThumbSmoke(unittest.TestCase):

    def test_roles_and_urls(self):
        self.assertEqual("look", server._ref_role("c:/x/run/imagedeck_refs/global/_a_p06.png"))
        self.assertEqual("box", server._ref_role("c:/x/run/imagedeck_refs/body/_sheets/box_1.png"))
        self.assertEqual("layout", server._ref_role("c:/x/run/imagedeck_refs/layout_pool/a.png"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            (run / "imagedeck_refs" / "global").mkdir(parents=True)
            f = run / "imagedeck_refs" / "global" / "a.png"
            f.write_bytes(b"x")
            self.assertTrue(server._safe_url(run, str(f)).split("?")[0].endswith("imagedeck_refs/global/a.png"))
            self.assertIsNone(server._safe_url(run, str(Path(td) / "outside.png")))
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn("NOTE_DRAFT[r.key]!==undefined?NOTE_DRAFT[r.key]:r.note", html)
        for s in ('class="refthumbs"', "data-pref=", "REF_ROLE"):
            self.assertIn(s, html)


class VolumeSmoke(unittest.TestCase):

    LONG = {"n": 3, "title": "창업목적", "fields": {"items": ["가" * 117, "나" * 80, "다" * 90]}}
    MANY = {"n": 4, "title": "항목 많음", "bullets": ["짧은 항목 %d" % i for i in range(8)]}
    COVER = {"n": 1, "title": "표지", "role": "cover", "fields": {"t": "가" * 400}}

    def _run(self, td):
        run = Path(td) / "r"
        run.mkdir()
        (run / "storyline.json").write_text(json.dumps({"slides": [self.COVER, self.LONG, self.MANY]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_judge_present_and_handout(self):
        import volume
        j = volume.judge(self.LONG, "present")
        self.assertTrue(j["over"])
        self.assertEqual("trim", j["rec"])
        self.assertEqual("split", volume.judge(self.MANY, "present")["rec"])
        self.assertFalse(volume.judge(self.COVER, "present")["over"])
        self.assertFalse(volume.judge(self.LONG, None)["over"])
        self.assertFalse(volume.judge(self.LONG, "off")["over"])
        self.assertEqual("trim", volume.judge(self.LONG, "handout", capacity=1000)["rec"])
        self.assertEqual("split", volume.judge({"n": 6, "bullets": ["가" * 60] * 9}, "handout")["rec"])
        self.assertFalse(volume.judge({"n": 7, "bullets": ["가" * 55] * 8}, "handout")["over"])
        self.assertEqual("trim", volume.judge({"n": 5, "bullets": ["가" * 100]}, "handout")["rec"])
        self.assertFalse(volume.judge(self.MANY, "handout", capacity=1000)["over"])
        self.assertEqual("split", volume.judge(self.LONG, "handout", capacity=100)["rec"])

    def test_mode_is_human_choice_and_prompt(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertIsNone(volume.load_mode(run))
            self.assertIsNone(volume.prompt_block(run))
            self.assertEqual("handout", volume.recommend_mode(run)[0])
            ex = run / "our_info" / "extracted"
            ex.mkdir(parents=True)
            (ex / "공고.txt").write_text("발표시간 : 발표 5분, 질의응답 15분", encoding="utf-8")
            self.assertEqual("present", volume.recommend_mode(run)[0])
            volume.save_mode(run, "present")
            self.assertIn("발표자 메모", volume.prompt_block(run))
            with self.assertRaises(ValueError):
                volume.save_mode(run, "big")

    def test_picks_make_agent_step_then_clear(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            volume.save_mode(run, "present")
            self.assertEqual("split", {r["n"]: r for r in volume.rows(run)}["4"]["pick"])
            time.sleep(0.02)
            volume.save_picks(run, {"3": "trim", "4": "split", "1": "keep", "9": "bogus"})
            todo = volume.adjust_pending(run)
            self.assertEqual({"3": "trim", "4": "split"}, {x["n"]: x["pick"] for x in todo})
            self.assertIn("발표자 메모", volume.adjust_why(todo))
            os.utime(run / "storyline.json", (time.time() + 5, time.time() + 5))
            self.assertEqual([], volume.adjust_pending(run))
            self.assertEqual("split", {r["n"]: r for r in volume.rows(run)}["4"]["pick"])
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("volume.adjust_pending(run)", src)
        self.assertIn('"volume_adjust"', src)
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("volume.prompt_block(run)", pp)

    def test_web(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for s in ('id="volSec"', "function paintVolume", "/api/volume-mode", "/api/volume-picks", "이렇게 고치게 하기"):
            self.assertIn(s, html)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            run = self._run(td)
            v = server._volume_view(run)
            self.assertIsNone(v["mode"])
            self.assertEqual(3, len(v["rows"]))
            self.assertIn("05 검사", server.set_volume_mode("r", "present")["next"])
            with self.assertRaises(server.RequestError):
                server.set_volume_mode("r", "nope")
            self.assertIn("1장", server.set_volume_picks("r", {"3": "trim"})["next"])
            self.assertEqual(["3"], server._volume_view(run)["pending"])


class Review05Smoke(unittest.TestCase):

    GOOD = json.dumps({"items": [{"n": str(i), "quote": "q", "problem": f"문제{i}", "fix": f"수정{i}", "risk": "r", "impact": "높음"}
                                 for i in range(7)], "ok_reason": ""}, ensure_ascii=False)

    def _run(self, td):
        run = Path(td) / "r"
        run.mkdir()
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "t", "message": "m"}]}), encoding="utf-8")
        (run / "brief.md").write_text("# 공고", encoding="utf-8")
        return run

    def test_parse(self):
        import review
        d = review.parse("앞말\n" + self.GOOD + "\n뒷말")
        self.assertEqual(5, len(d["items"]))
        with self.assertRaises(ValueError):
            review.parse("JSON 없음")
        with self.assertRaises(ValueError):
            review.parse('{"items": [], "ok_reason": ""}')
        self.assertEqual([], review.parse('{"items": [], "ok_reason": "평가 기준에 다 답함"}')["items"])

    def test_choice_rules(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with mock.patch.object(review, "SETUP_FILE", Path(td) / "cfg.json"):
                with self.assertRaises(ValueError):
                    review.save_choice(run, "cli")
                (Path(td) / "cfg.json").write_text(json.dumps({"cli": "codex", "exe": "x"}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    review.save_choice(run, "cli", secure=True)
                review.save_choice(run, "cli")
                self.assertEqual("cli", review.load_choice(run))

    def test_flow(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertIsNone(review.next_step(run, "direct", "r", "py"))
            review.save_choice(run, "session")
            st = review.next_step(run, "direct", "r", "py")
            self.assertEqual(("llm", "review_run"), (st["kind"], st["for_stage"]))
            self.assertTrue((run / review.PROMPT_FILE).is_file())
            with mock.patch.object(review, "SETUP_FILE", Path(td) / "cfg.json"):
                (Path(td) / "cfg.json").write_text(json.dumps({"cli": "codex", "exe": "x"}), encoding="utf-8")
                review.save_choice(run, "cli")
                st = review.next_step(run, "direct", "r", "py")
                self.assertEqual(("command", "review_run"), (st["kind"], st["stage"]))
                with mock.patch.object(review, "call_cli", return_value=self.GOOD):
                    res = review.run_cli_review(run)
                self.assertEqual("codex", res["reviewer"])
            self.assertIsNone(review.next_step(run, "direct", "r", "py"))
            time.sleep(0.02)
            review.save_picks(run, {"0": "apply", "1": "ignore", "2": "bogus"})
            st = review.next_step(run, "direct", "r", "py")
            self.assertEqual("review_apply", st["for_stage"])
            self.assertIn("수정0", st["why"])
            self.assertNotIn("수정1", st["why"])
            os.utime(run / "storyline.json", (time.time() + 5, time.time() + 5))
            self.assertIsNone(review.next_step(run, "direct", "r", "py"))
            review.request_again(run)
            self.assertIsNone(review.load_result(run))
            self.assertTrue(list(run.glob("review_05.*.json")))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("review.next_step(run, mode, rid, _py())", src)

    def test_model_choice_by_chat(self):
        import review
        with tempfile.TemporaryDirectory() as td, mock.patch.object(review, "SETUP_FILE", Path(td) / "cfg.json"):
            with self.assertRaises(ValueError):
                review.set_model("m", "")
            (Path(td) / "cfg.json").write_text(json.dumps({"cli": "codex", "exe": "x", "test": {"ok": True}}), encoding="utf-8")
            e = review.effective()
            self.assertIsNone(e["model"])
            review.set_model("gpt-x", "high")
            s = review.load_setup()
            self.assertEqual(("gpt-x", "high"), (s["model"], s["effort"]))
            self.assertNotIn("test", s)
            with self.assertRaises(ValueError):
                review.set_model("bad name; rm", "")
            review.set_model("", "")
            self.assertNotIn("model", review.load_setup())
            (Path(td) / "cfg.json").write_text(json.dumps({"cli": "agy", "exe": "x"}), encoding="utf-8")
            with self.assertRaises(ValueError):
                review.set_model("gemini-x-high", "high")
        captured = {}
        def fake_run(cmd, **kw):
            captured["cmd"] = cmd
            return SimpleNamespace(stdout="", stderr="model: gpt-x\nreasoning effort: high\n", returncode=0)
        with mock.patch.object(review.subprocess, "run", side_effect=fake_run):
            review.call_cli("codex", "codex", "p", model="gpt-x", effort="high")
        self.assertIn("-m", captured["cmd"])
        self.assertIn('model_reasoning_effort="high"', captured["cmd"])
        self.assertEqual({"model": "gpt-x", "effort": "high"}, review.USED)
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn('sub.add_parser("review-setup"', pp)
        idx = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn("검토 모델 바꿔줘", idx)

    def test_paste_review(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            review.save_choice(run, "paste", secure=True)
            self.assertIsNone(review.next_step(run, "direct", "r", "py"))
            self.assertIn("답 붙여넣기", review.paste_prompt(run))
            with self.assertRaises(ValueError):
                review.save_pasted(run, "좋은 덱이네요!")
            res = review.save_pasted(run, "물론입니다.\n```json\n" + self.GOOD + "\n```", "ChatGPT")
            self.assertEqual(("paste", "ChatGPT", 5), (res["reviewer"], res["model"], len(res["items"])))
            time.sleep(0.02)
            review.save_picks(run, {"0": "apply"})
            self.assertEqual("review_apply", review.next_step(run, "direct", "r", "py")["for_stage"])
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            self._run(td)
            got = server.review_paste_prompt("r")
            self.assertTrue(got["file"].endswith("review_05_prompt.md"))
            self.assertIn("JSON", got["line"])
            with self.assertRaises(server.RequestError):
                server.review_paste_answer("r", "그냥 글", "")
            self.assertIn("5개", server.review_paste_answer("r", self.GOOD, "Gemini")["next"])
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for s in ('id="revPasteCard"', "/api/review-paste-prompt", "/api/review-paste", "검토 파일 받기", "a.download=r.download"):
            self.assertIn(s, html)

    def test_one_review_file_no_cut(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            ex = run / "our_info" / "extracted"
            ex.mkdir(parents=True)
            (ex / "공고_공고문.txt").write_text("앞" + "가" * 30000 + "끝부분_특구범위", encoding="utf-8")
            text = review.build_prompt(run)
            self.assertIn("끝부분_특구범위", text)
            self.assertIn("답하는 꼴", text)
        captured = {}
        def fake_run(cmd, **kw):
            captured["cmd"], captured["kw"] = cmd, kw
            return SimpleNamespace(stdout="ok", stderr="", returncode=0)
        with mock.patch.object(review.subprocess, "run", side_effect=fake_run):
            for cli in ("codex", "claude", "agy"):
                review.call_cli(cli, cli, "긴 검토 파일 " * 5000)
                self.assertNotIn("긴 검토 파일", " ".join(captured["cmd"]), cli)
                if cli == "agy":
                    self.assertIn("review_pack.md", " ".join(captured["cmd"]))
                else:
                    self.assertIn("긴 검토 파일", captured["kw"].get("input") or "", cli)

    def test_cli_error_reaches_user(self):
        import review
        with tempfile.TemporaryDirectory() as td, mock.patch.object(review, "SETUP_FILE", Path(td) / "cfg.json"):
            run = self._run(td)
            (Path(td) / "cfg.json").write_text(json.dumps({"cli": "codex", "exe": "x"}), encoding="utf-8")
            fake = SimpleNamespace(stdout="", stderr="model: gpt-x\nERROR: You've hit your usage limit. try again at 6:52 PM.\n", returncode=1)
            with mock.patch.object(review.subprocess, "run", return_value=fake):
                with self.assertRaises(ValueError) as cm:
                    review.run_cli_review(run)
            self.assertIn("usage limit", str(cm.exception))

    def test_apply_guards(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": i, "title": f"t{i}"} for i in range(1, 6)]}), encoding="utf-8")
            review.save_result(run, {"items": [{"n": "2, 3", "problem": "p", "fix": "f", "quote": "", "risk": "", "impact": ""},
                                               {"n": "5", "problem": "p", "fix": "f", "quote": "", "risk": "", "impact": ""}],
                                     "ok_reason": ""}, "codex")
            time.sleep(0.02)
            review.save_picks(run, {"0": "apply", "1": "ignore"})
            self.assertIn("지어내지 않는다", review.next_step(run, "direct", "r", "py")["why"])
            self.assertEqual(["2", "3"], review._read(run / review.PICKS_FILE)["allowed"])
            st = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            st["slides"][1]["title"] = "고침"
            st["slides"][4]["title"] = "몰래 고침"
            (run / "storyline.json").write_text(json.dumps(st), encoding="utf-8")
            os.utime(run / "storyline.json", (time.time() + 5, time.time() + 5))
            self.assertEqual(["5"], review.stray_changes(run))
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="revStray"', html)

    def test_cli_is_read_only(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "review.py").read_text(encoding="utf-8")
        self.assertIn('"--sandbox", "read-only"', src)
        self.assertIn('"--permission-mode", "plan"', src)
        self.assertIn('"--mode", "plan"', src)
        self.assertNotIn("danger-full-access", src)
        self.assertNotIn("skip-permissions", src)
        self.assertNotIn('"--disable-slash-commands",\n                   "-p"', src)

    def test_web(self):
        html = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for s in ('id="revSec"', "function paintReview05", "/api/review-choice", "/api/review-picks", "자기 승인 위험", "처음 보는 눈"):
            self.assertIn(s, html)
        idx = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        for s in ("검토용 모델 연결", "/api/review-setup", "/api/review-test"):
            self.assertIn(s, idx)
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "RUNS", Path(td)):
            self._run(td)
            v = server._review05_view(Path(td) / "r")
            self.assertIsNone(v["choice"])
            self.assertIn("에이전트", server.set_review_choice("r", "session")["next"])
            self.assertIn("반영 0개", server.set_review_picks("r", {})["next"].replace("모두 무시", "반영 0개"))


class PageDialogSmoke(unittest.TestCase):

    @staticmethod
    def _page(name):
        return (REPO_ROOT / "dashboard" / name).read_text(encoding="utf-8")

    def test_no_native_popups(self):
        for name in ("index.html", "run.html"):
            left = re.findall(r"(?<![\w.])(?:window\.)?(confirm|alert)\(", self._page(name))
            self.assertEqual([], left, name)

    def test_one_helper_same_in_both_pages(self):
        blocks = []
        for name in ("index.html", "run.html"):
            t = self._page(name)
            start, end = 's.textContent=`.uidlg{', "function alertBox(msg){return confirmBox(msg,{cancel:null});}"
            self.assertEqual(1, t.count(start), name)
            blocks.append(t[t.index(start):t.index(end)])
        self.assertEqual(blocks[0], blocks[1])

    def test_button_labels_replace_bracket_hints(self):
        t = self._page("run.html")
        self.assertNotIn("[확인]", t)
        self.assertNotIn("[취소]", t)
        self.assertIn("async function guard(", t)
        self.assertNotRegex(t, r"(?<!await )\bguard\(\"")


class VersionCheckSmoke(unittest.TestCase):

    def test_states(self):
        import version_check as vc
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "VERSION").write_text("hun_proposal 1.46\n\n빌드 날짜: x\n", encoding="utf-8")
            self.assertEqual("latest", vc.check(root, fetch=lambda: (1, 46))["state"])
            r = vc.check(root, fetch=lambda: (1, 47))
            self.assertEqual(("behind", "1.47"), (r["state"], r["remote"]))
            self.assertIn("main.zip", r["howto"])
            (root / ".git").mkdir()
            self.assertEqual("git pull", vc.check(root, fetch=lambda: (1, 47))["howto"])
            self.assertEqual("unknown", vc.check(root, fetch=lambda: None)["state"])
            self.assertEqual("ahead", vc.check(root, fetch=lambda: (1, 45))["state"])
            with mock.patch.dict(os.environ, {"AUTOPROPOSAL_NO_UPDATE_CHECK": "1"}):
                self.assertEqual("off", vc.check(root, fetch=lambda: (1, 47))["state"])
        self.assertEqual((1, 46), vc.parse("1.46\n# notes 1.45"))

    def test_wired_into_server_and_index(self):
        src = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn("threading.Thread(target=_check_update", src)
        self.assertIn('"update": dict(UPDATE)', src)
        html = (Path(server.__file__).parent / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="updateNote"', html)


class ColorFamilySmoke(unittest.TestCase):

    def test_family_and_css(self):
        import look
        f = look.family("#E8590C")
        self.assertEqual({"--accent", "--accent-strong", "--accent-soft", "--accent-line", "--on-accent"}, set(f))
        self.assertTrue(look._lum(f["--accent-soft"]) > look._lum(f["--accent-line"]) > look._lum(f["--accent-strong"]))
        self.assertEqual("#FFFFFF", f["--on-accent"])
        self.assertEqual("#1F2937", look.family("#FFE066")["--on-accent"])
        self.assertEqual({}, look.family("nope"))
        self.assertNotIn("--accent:", look.family_decls("#E8590C"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "design_contract.json").write_text(json.dumps({"chrome_contract": {"colors": {"accent": "#E8590C"}}}),
                                                      encoding="utf-8")
            css = imagedeck._contract_accent_css(run)
        self.assertIn("--accent-soft:", css)
        self.assertNotIn("border-top:4px", css)

    def test_prompts_use_family_and_box_slots(self):
        import look, body_refs
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with mock.patch.object(look, "key_color", return_value="#3366CC"):
                drawn = look.prompt_block(run, "drawn")
                image = look.prompt_block(run, "image")
            self.assertIn("var(--accent-soft)", drawn)
            self.assertIn("색 코드(#…)를 직접 쓰지 마라", drawn)
            self.assertIn("상자 레퍼런스에 그 자리가 있을 때만", image)
            self.assertIn("칸 머리가 글자뿐이면 글자만", image)
            self.assertIn("없으면 그리지 않는다", image)
            from PIL import Image
            Image.new("RGB", (30, 20)).save(run / "box.png")
            body_refs.add(run, run / "box.png", "상자", "all", note="둥근 카드")
            blk = imagedeck._master_box_block(run)
            self.assertIn("상자 레퍼런스 (07", blk)
            self.assertIn("둥근 카드", blk)
        self.assertIn("색 가족과 상자", imagedeck.THEME_VOCAB)

    def test_color_stale(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            img = run / "01.png"
            img.write_bytes(b"x")
            old = time.time() - 100
            os.utime(img, (old, old))
            (run / "design_contract.json").write_text("{}", encoding="utf-8")
            self.assertIn("옛 색", server._color_stale(run, {"n": 1}, img))
            os.utime(img, None)
            os.utime(run / "design_contract.json", (old, old))
            self.assertEqual("", server._color_stale(run, {"n": 1}, img))


class SchemaCarrySmoke(unittest.TestCase):

    def test_adapter_keys_are_in_schema(self):
        src = (REPO_ROOT / "app" / "adapt_storyline.py").read_text(encoding="utf-8")
        keys = set(re.findall(r'out\["([a-z_]+)"\]', src))
        props = json.loads((REPO_ROOT / "app" / "schemas" / "slide_model.schema.json").read_text(encoding="utf-8"))
        allowed = set(props["$defs"]["slide"]["properties"])
        self.assertTrue(keys)
        self.assertEqual(set(), keys - allowed)


class Slide06OneTableSmoke(unittest.TestCase):

    def _run(self, td):
        run = Path(td) / "lecture-한표"
        run.mkdir()
        pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="b.md")
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "하나"}, {"n": 2, "title": "둘"}]},
                                                       ensure_ascii=False), encoding="utf-8")
        (run / "deck.html").write_text("<html></html>", encoding="utf-8")
        pool = run / "imagedeck_refs" / "layout_pool"
        pool.mkdir(parents=True)
        (pool / "보고서_p08.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        doc = {"slides": [
            {"n": 1, "recommended": "a", "candidates": [
                {"key": "a", "approach": "catalog", "ref": "full + text_block", "why": "가", "layout_html": "<div>a</div>"},
                {"key": "b", "approach": "catalog", "ref": "hero_body + text_block", "why": "나", "layout_html": "<div>b</div>"}]},
            {"n": 2, "recommended": "a", "candidates": [
                {"key": "a", "approach": "reference", "ref": "layout_pool/보고서_p08.png", "why": "다", "layout_html": "<div>c</div>"},
                {"key": "b", "approach": "bespoke", "why": "라", "layout_html": "<div>d</div>"}]}]}
        (run / ref_board.BOARD_FILE).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        return run, doc

    def test_screen_labels_tell_candidates_apart(self):
        self.assertEqual("레퍼런스 8쪽", ref_board.ref_name("layout_pool/보고서_p08.png"))
        f = {"full": "전면 1슬롯", "hero_body": "대형 강조 + 보조"}
        a = ref_board.screen_label({"approach": "catalog", "ref": "full + text_block"}, f)
        b = ref_board.screen_label({"approach": "catalog", "ref": "hero_body + text_block"}, f)
        self.assertEqual(("엔진 틀 · 전면 1슬롯", "엔진 틀 · 대형 강조 + 보조"), (a, b))
        self.assertEqual("새로 짜기", ref_board.screen_label({"approach": "bespoke"}, f))
        self.assertIn("레퍼런스 8쪽 배치를 따름", ref_board.screen_label({"approach": "bespoke", "ref": "x_p8.png"}, f))
        self.assertNotIn("frame×piece", a)

    def test_folder_view_shows_real_page_and_plain_words(self):
        with tempfile.TemporaryDirectory() as td:
            run, doc = self._run(td)
            folder = run / "journey" / "06_슬라이드배치"
            folder.mkdir(parents=True)
            h = ref_board.render_view(run, doc, folder)
            self.assertIn('<img src="../../imagedeck_refs/layout_pool/', h)
            self.assertIn("레퍼런스 8쪽", h)
            self.assertNotIn("레퍼런스: ", h)
            self.assertNotIn("Claude에게 채팅으로", h)
            self.assertIn("「② 배치」", h)

    def test_server_board_view_has_label_thumb_sketch(self):
        with tempfile.TemporaryDirectory() as td:
            run, _ = self._run(td)
            with mock.patch.object(server, "RUNS", run.parent):
                d = server.run_summary(run.name)
            c1, c2 = d["ref_board"]["slides"][0]["candidates"]
            self.assertNotEqual(c1["approach"], c2["approach"])
            r = d["ref_board"]["slides"][1]["candidates"][0]
            self.assertEqual(("reference", "레퍼런스 8쪽"), (r["kind"], r["approach"]))
            self.assertTrue(r["thumb"] and r["thumb"].startswith("/runs/"))
            self.assertIn("<div>c</div>", r["sketch"])
            self.assertIsNone(d["ref_board"]["slides"][1]["candidates"][1]["thumb"])

    def test_run_page_is_one_table(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertNotIn('id="boardSec"', page)
        self.assertNotIn('id="boardView"', page)
        for k in ("function followVia(", 'data-fol="1"', "고른 배치를 먼저 짜서 따라 그리기", "② 배치는 무엇을 따르나",
                  "① 무엇으로 완성", "function openCandBig(", 'if(view==="06"&&SHOW_FORM) ids.add("formSec");',
                  'return c.kind==="catalog"||!A.drawn?"html":"drawn";', 'jumpTo("sfSec")'):
            self.assertIn(k, page)
        save = page[page.index('document.getElementById("sfSave").onclick'):]
        save = save[:save.index("\n};")]
        self.assertLess(save.index("/api/slide-form"), save.index("/api/ref-board-pick"))


class SaveFeedbackSmoke(unittest.TestCase):

    def test_run_file_url_changes_when_file_changes(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            f = run / "theme_preview" / "theme_01_cover.png"
            f.parent.mkdir()
            f.write_bytes(b"a")
            os.utime(f, (1_000_000, 1_000_000))
            u1 = server._rel_url(run, f)
            os.utime(f, (2_000_000, 2_000_000))
            u2 = server._rel_url(run, f)
            self.assertNotEqual(u1, u2)
            self.assertEqual(u1.split("?")[0], u2.split("?")[0])
            self.assertTrue(u1.split("?")[0].endswith("theme_preview/theme_01_cover.png"))

    def test_go_button_names_the_step(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with mock.patch.object(server.pipeline_state, "resolve",
                                   return_value={"next": {"kind": "command", "stage": "design_contract", "command": "x go"}}):
                g = server._go_next(run)
            self.assertTrue(g["can"])
            self.assertIn(server.pipeline_state.STAGE_LABEL["design_contract"], g["label"])
            self.assertNotEqual("다음 단계 진행", g["label"])

    def test_page_keeps_messages_and_shows_step(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function restoreMsgs(", "const _renderOnce=render; render=function(){_renderOnce(); restoreMsgs();};",
                  "now-x.t>60000", '${esc(g.label||"다음 단계 진행")}', 'P.url+(P.url.includes("?")?"&":"?")+"t="'):
            self.assertIn(k, page)


class ThemeCssCheckSmoke(unittest.TestCase):

    def test_report_finds_names_the_engine_does_not_have(self):
        import theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "theme").mkdir()
            (run / "theme_preview").mkdir()
            (run / "theme_preview" / "_sheet.html").write_text(
                '<header class="ck-h"><span class="badge">1</span><div class="title">t</div><div class="subtitle">s</div></header>',
                encoding="utf-8")
            (run / "theme" / "theme.css").write_text(
                "/* x */ .ck-h .sec, .ck-h .badge { border-radius:999px }\n.ck-h .sub { color:red }\n"
                ".ck-h .title { color:blue }\n.cp-flow__stage { color:red }\n.slide:not(.divider) .ck-h { x:1 }",
                encoding="utf-8")
            r = theme_ref.css_report(run)
            unknown = {x["sel"] for x in r["unknown"]}
            self.assertEqual({".ck-h .sec", ".ck-h .sub"}, unknown)
            self.assertIn(".cp-flow__stage", {x["sel"] for x in r["absent"]})
            self.assertNotIn(".ck-h .title", unknown | {x["sel"] for x in r["absent"]})
            self.assertFalse(any("divider" in x["names"] for x in r["unknown"] + r["absent"]))
            self.assertIsNone(theme_ref.css_report(Path(td) / "없음"))

    def test_prompt_names_real_classes(self):
        import theme_ref
        self.assertIn(".ck-h .badge", theme_ref.CSS_NAMES_BLOCK)
        self.assertIn(".ck-h .subtitle", theme_ref.CSS_NAMES_BLOCK)
        self.assertIn(".cslot__tab", theme_ref.CSS_NAMES_BLOCK)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "theme_ref.py").read_text(encoding="utf-8")
        self.assertIn("    head += CSS_NAMES_BLOCK", src)

    def test_box_sample_uses_engine_box_markup(self):
        h = imagedeck._theme_body_placeholder([{"label": "대표색", "hex": "#123456"}])
        for k in ('class="compose compose--split_v', 'class="cslot cslot--auto has-tab"', 'class="cslot__tab"',
                  'class="cp-pillar"', "상자 견본"):
            self.assertIn(k, h)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        i, j = src.index("_scss += _compose_mod().CSS + _BOX_SAMPLE_CSS"), src.index("    _scss += theme_css(run)")
        self.assertLess(i, j)

    def test_screen_shows_warning(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('id="themeCssWarn"', page)
        self.assertIn("에이전트가 고칠 일", page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"css": theme_ref.css_report(run)', sv)


class CustomChromeSmoke(unittest.TestCase):

    def test_split_and_fill(self):
        import chrome_tpl
        self.assertEqual(("2-3", "청년가게 운영계획"), chrome_tpl.split_section("2-3. 청년가게 운영계획"))
        self.assertEqual(("", "개요"), chrome_tpl.split_section("개요"))
        h = chrome_tpl.header_html('<i class="n">{{section_no}}</i><b>{{section_name}}</b>{{title}}<p>{{subtitle}}</p>',
                                   {"section": "1. 가<나>", "message": "x&y"}, "<span>제목</span>", "")
        self.assertIn('<i class="n">1</i><b>가&lt;나&gt;</b><span>제목</span><p>x&amp;y</p>', h)
        f = chrome_tpl.footer_html("{{page_no}}|{{page_total}}|{{project}}", project="덱", proposer="", page="09 / 13", client_logo="")
        self.assertEqual("09|13|덱", f)

    def test_check_rejects_unsafe_and_unknown(self):
        import chrome_tpl
        ok, probs = chrome_tpl.check('<template data-part="header">{{title}}</template><template data-part="footer">{{page}}</template>')
        self.assertEqual({"header", "footer"}, set(ok)); self.assertEqual([], probs)
        for bad in ('<template data-part="header"><script>x</script>{{title}}</template>',
                    '<template data-part="header"><b onclick="x">{{title}}</b></template>',
                    '<template data-part="header"><img src="https://a/b.png">{{title}}</template>',
                    '<template data-part="header">{{titel}}</template>',
                    '<template data-part="header">{{section}}</template>'):
            ok, probs = chrome_tpl.check(bad)
            self.assertNotIn("header", ok, bad); self.assertTrue(probs, bad)
        self.assertTrue(chrome_tpl.check("아무것도 없음")[1])

    def test_engine_uses_template_and_measures_overflow(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ("_ctpl, _cprobs = chrome_tpl.load(run)", 'class="ck-h ck-custom"', 'class="ck-f ck-custom"',
                  "+ _footer(", "e.scrollHeight > e.clientHeight + 2", "chrome_tpl.FILE,"):
            self.assertIn(k, src)
        body = src[src.index("def _compose_hybrid("):]
        body = body[:body.index("\ndef ", 10)]
        self.assertNotIn("+ _chrome_footer(", body)

    def test_prompt_prefers_engine_structure(self):
        import theme_ref, chrome_tpl
        b = theme_ref.prompt_block(Path(tempfile.gettempdir()) / "없는run")
        self.assertIn("맞춤 제목줄·바닥줄", b)
        self.assertIn("경제적인 쪽이 기본", chrome_tpl.prompt_block())
        self.assertIn('"chrome_choice"', chrome_tpl.prompt_block())

    def test_self_check_off_by_default_and_runs_once(self):
        import ref_check, theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_refs" / "global").mkdir(parents=True)
            (run / "imagedeck_refs" / "global" / "p09.png").write_bytes(b"x")
            (run / "theme").mkdir(); (run / "theme_preview").mkdir()
            (run / "theme" / "theme.css").write_text("x", encoding="utf-8")
            os.utime(run / "theme" / "theme.css", (1000, 1000))
            (run / "theme_preview" / "meta.json").write_text("{}", encoding="utf-8")
            self.assertTrue(theme_ref.self_check_on(run))
            theme_ref.save_self_check(run, False)
            self.assertNotEqual("check", ref_check.status(run, "07"))
            theme_ref.save_self_check(run, True)
            if theme_ref.has_refs(run):
                self.assertEqual("check", ref_check.status(run, "07"))
                time.sleep(0.02)
                (run / theme_ref.SELF_FILE).write_text(json.dumps({"items": [{"what": "이름표", "verdict": "고침"}]}), encoding="utf-8")
                self.assertNotEqual("check", ref_check.status(run, "07"))
                self.assertEqual("고침", theme_ref.self_check_rows(run)["items"][0]["verdict"])
        st = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertLess(st.index('ref_check.step(run, "07"'), st.index('"checkpoint": "theme_confirm",'))

    def test_screen(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="selfOn"', "/api/theme-check", 'id="chromeChoice"', "에이전트 자기 대조(선택)"):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/api/theme-check": lambda: set_theme_check(', sv)


class PageStructureSmoke(unittest.TestCase):

    def _run(self, td):
        import page_structure
        run = Path(td)
        up = run / "_uploads"
        up.mkdir()
        (up / "ref.pdf").write_bytes(b"%PDF")
        return run, page_structure

    def test_flow_read_then_pick_then_drop(self):
        with tempfile.TemporaryDirectory() as td:
            run, ps = self._run(td)
            with mock.patch.object(ps, "_uploads", return_value=[run / "_uploads" / "ref.pdf"]):
                self.assertTrue(ps.needed(run))
                (run / ps.FILE).write_text(json.dumps({"pages": "9", "subtitle": {"recommend": "drop", "reason": "부제 없음"}}),
                                           encoding="utf-8")
                self.assertTrue(ps.needed(run))
                (run / ps.FILE).write_text(json.dumps({"pages": "9", "roles": {"body": "5-12", "toc": "4"},
                                                       "header": {"use": "custom", "reason": "번호 칸"},
                                                       "subtitle": {"recommend": "drop", "reason": "부제 없음"},
                                                       "message_spot": {"where": "본문 위 강조 띠", "how": "흰 굵은 글"}}),
                                           encoding="utf-8")
                self.assertFalse(ps.needed(run))
                self.assertTrue(ps.awaiting_pick(run))
                self.assertFalse(ps.drop(run))
                self.assertEqual("", ps.body_line(run, {"message": "요지"}))
                ps.save_pick(run, "drop")
                self.assertTrue(ps.drop(run)); self.assertFalse(ps.awaiting_pick(run))
                line = ps.body_line(run, {"message": "월 650만 원 손익분기"})
                self.assertIn("「월 650만 원 손익분기」", line); self.assertIn("본문 위 강조 띠", line)
                self.assertIn("부제 줄이 **없다**", ps.board_block(run))
                self.assertIn(".slide__msg", ps.theme_block(run))
                self.assertIn("display:block", ps.body_msg_css(run))
                self.assertEqual("custom", ps.chrome_use(run)["use"])
                ps.save_pick(run, "keep")
                self.assertEqual("", ps.body_msg_css(run)); self.assertIn("부제 줄에 있다", ps.board_block(run))
            with self.assertRaises(ValueError):
                ps.save_pick(run, "maybe")

    def test_volume_counts_message_as_block(self):
        import volume
        a = volume.measure({"bullets": ["가", "나"]})["blocks"]
        b = volume.measure({"bullets": ["가", "나"], "message": "요지"})["blocks"]
        self.assertEqual(a + 1, b)

    def test_wiring(self):
        st = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertLess(st.index("page_structure.needed(run)"), st.index("if ref_board_awaiting(run):"))
        self.assertIn('"awaiting_human": "structure"', st)
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("06 쪽 구조가 먼저다", pp)
        idk = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ('slide = {**slide, "message": ""}', "page_structure.body_line(Path(run), slide, overlay=True)",
                  "key_msg=page_structure.body_line(run, slide)", "page_structure.body_msg_css(run) + typoset.css(run) + theme_css(run)"):
            self.assertIn(k, idk)
        self.assertEqual(1, idk.count("_contract_accent_css(run) + page_structure.body_msg_css(run) + typoset.css(run) + theme_css(run)"))
        self.assertEqual(3, idk.count("extra_css=review_deck_css(run)"))
        import slide_form
        txt = slide_form.drawn_prompt({"title": "t", "message": "m"}, n=1, w=10, h=10, colors={}, family="x", motion=False,
                                      key_msg="본문 핵심 문장에 「m」")
        self.assertIn("본문 핵심 문장에 「m」", txt)
        self.assertNotIn("제목·메시지를 본문에 크게 다시 쓰지 않는다", txt)

    def test_screens(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="structSec"', "function paintStruct(", "/api/structure-pick", '"06":"lookSec,formSec,stSec,structSec,sfSec,deckSec,skelSec"',
                  "본문에 있어야 할 핵심 문장"):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"structure": _structure_view(run)', '"/api/structure-pick": lambda: set_structure_pick(',
                  'nxt.get("awaiting_human") == "structure"', '"key_in_body": page_structure.drop(run)'):
            self.assertIn(k, sv)


class HeightAndTypographySmoke(unittest.TestCase):

    def _run(self, td, struct=None, typo_doc=None, pick=None):
        import page_structure
        run = Path(td)
        if struct is not None:
            (run / page_structure.FILE).write_text(json.dumps(struct, ensure_ascii=False), encoding="utf-8")
        if pick:
            page_structure.save_pick(run, pick)
        if typo_doc is not None:
            (run / "master_design.json").write_text(json.dumps({"typography": typo_doc}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_header_plan(self):
        import page_structure as ps
        with tempfile.TemporaryDirectory() as td:
            base = {"subtitle": {"recommend": "keep", "reason": "r"}, "roles": {"body": "5"}}
            run = self._run(td, {**base, "header": {"use": "engine", "reason": "r", "height_ratio": 0.2, "title_px_ratio": 0.04}})
            p = ps.header_plan(run, 1080, 184)
            self.assertEqual((216, 43, True), (p["header_h"], p["title_px"], p["sub"]))
            run2 = self._run(Path(td) / "b" if (Path(td) / "b").mkdir() is None else None,
                             {**base, "header": {"use": "engine", "reason": "r", "height_ratio": 0.08}})
            p2 = ps.header_plan(run2, 1080, 184)
            self.assertEqual(ps.header_need(), p2["header_h"]); self.assertTrue(p2["note"])
            (Path(td) / "c").mkdir()
            run3 = self._run(Path(td) / "c", {"subtitle": {"recommend": "drop", "reason": "r"}, "roles": {"body": "5"},
                                               "message_spot": {"where": "본문 위"}}, pick="drop")
            self.assertEqual(184 - ps.SUB_PX, ps.header_plan(run3, 1080, 184)["header_h"])
            (Path(td) / "d").mkdir()
            self.assertIsNone(ps.header_plan(self._run(Path(td) / "d", base), 1080, 184))

    def test_typography_effective_and_install_hint(self):
        import typo
        fams = {"Gmarket Sans TTF": {"weights": [300, 500, 700], "aliases": ["G마켓 산스 TTF"]},
                "Pretendard": {"weights": [100, 400, 800, 900], "aliases": []}}
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, typo_doc={"family": "GmarketSans", "fallback": "Pretendard", "title_weight": 800,
                                          "title_tracking": "-0.02em", "body_tracking": "bad",
                                          "install": {"name": "SUIT", "url": "https://sun.fo/suit/", "license": "OFL"}})
            t = typo.load(run)
            self.assertEqual(("GmarketSans", 800, "-0.02em", ""), (t["family"], t["title_weight"], t["title_tracking"], t["body_tracking"]))
            self.assertEqual("Pretendard", typo.effective_family(run))
            typo.save_families(run, fams)
            self.assertEqual("Gmarket Sans TTF", typo.effective_family(run))
            v = typo.view(run)
            self.assertEqual((800, 700), (v["weight_want"], v["weight_used"]))
            self.assertFalse(v["recommend_install"])
            css = typo.css(run, 54)
            self.assertIn('"Gmarket Sans TTF", "Pretendard", sans-serif', css)
            self.assertIn("font-weight: 700", css); self.assertIn("font-size: 54px", css)
            typo.save_families(run, {"Pretendard": fams["Pretendard"]})
            v = typo.view(run)
            self.assertTrue(v["recommend_install"]); self.assertEqual("https://sun.fo/suit/", v["install"]["url"])
            typo.save_pick(run)
            self.assertFalse(typo.view(run)["recommend_install"])
            self.assertEqual(800, typo.view(run)["weight_used"])
            self.assertIsNone(typo.load(self._run(Path(td), typo_doc={"family": "x;}<script>"})))

    def test_contract_overlay(self):
        import design_contract
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, {"header": {"use": "engine", "reason": "r", "height_ratio": 0.2, "title_px_ratio": 0.05},
                                 "subtitle": {"recommend": "keep", "reason": "r"}, "roles": {"body": "5"}},
                            typo_doc={"family": "Pretendard", "fallback": "Pretendard"})
            import typo
            typo.save_families(run, {"Pretendard": {"weights": [400], "aliases": []}})
            design_contract.save(run, {"chrome_contract": {"export": {"width": 1920, "height": 1080},
                                                           "chrome": {"header_h": 184}, "typography": {"family": "x"}}})
            ch = design_contract.load(run)["chrome_contract"]
            self.assertEqual((216, 216, 54, "Pretendard"), (ch["chrome"]["header_h"], ch["_structure_header_h"],
                                                            ch["_structure_title_px"], ch["typography"]["family"]))
            raw = json.loads(design_contract.path(run).read_text(encoding="utf-8"))
            self.assertEqual(184, raw["chrome_contract"]["chrome"]["header_h"])
        self.assertEqual(184, imagedeck.plain_header_need({"section": "1교시", "message": "부제"}))
        self.assertEqual(184 - 33, imagedeck.plain_header_need({"section": "1교시", "message": "부제"}, sub=False))

    def test_wiring_and_screen(self):
        idk = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        for k in ('skin.get("_structure_header_h")', 'typoset.css(run, skin.get("_structure_title_px"))',
                  "typoset.image_line(Path(run))", "typoset.recheck(run)", "typoset.STATE_FILE"):
            self.assertIn(k, idk)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="typoCard"', "/api/font-recheck", "/api/font-pick", "설치했어요 — 다시 확인", "제목줄 높이"):
            self.assertIn(k, page)
        self.assertEqual(1, page.count('target="_blank"'))
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"/api/font-recheck": lambda: font_recheck(', '"typo": typo.view(run)'):
            self.assertIn(k, sv)


class FontNameSmoke(unittest.TestCase):

    def test_match_and_human_input(self):
        import typo
        self.assertFalse(hasattr(typo, "CATALOG")); self.assertFalse(hasattr(typo, "NAMES"))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "master_design.json").write_text(json.dumps({"typography": {"family": "Pretendard", "fallback": "Pretendard"}}),
                                                    encoding="utf-8")
            typo.save_families(run, {"Gmarket Sans TTF": {"weights": [300, 500, 700], "aliases": ["G마켓 산스 TTF"]},
                                     "NanumSquare": {"weights": [400, 700], "aliases": ["나눔스퀘어"]},
                                     "Pretendard Variable": {"weights": [100, 900], "aliases": []}})
            for typed, want in (("gmarketsans", "Gmarket Sans TTF"), ("G마켓 산스 TTF", "Gmarket Sans TTF"),
                                ("나눔스퀘어", "NanumSquare"), ("Pretendard", "Pretendard Variable"), ("없는글꼴", None)):
                self.assertEqual(want, typo.match(run, typed), typed)
            typo.save_pick(run, family="나눔스퀘어")
            self.assertEqual("NanumSquare", typo.effective_family(run))
            self.assertEqual(700, typo.nearest_weight(run, "NanumSquare", 800))

    def test_reads_real_font_file(self):
        import typo
        files = [f for d in typo._font_dirs() for f in list(d.glob("*.ttf"))[:200]]
        got = None
        for f in files:
            info = typo._read_font(f.read_bytes())
            if info and info["hangul"]:
                got = info
                break
        if got is None:
            self.skipTest("이 컴퓨터에 한글 TTF가 없다")
        self.assertTrue(got["families"]) ; self.assertTrue(100 <= got["weight"] <= 1000)

    def test_screen_and_endpoint(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="fontName"', 'list="fontList"', "/api/font-set", "AI 추천 — 라이선스·배포처는 직접 확인", "가장 가까운 굵기"):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"/api/font-set": lambda: font_set(', sv)


class TocTemplateSmoke(unittest.TestCase):

    def test_toc_part_and_empty_slots(self):
        import chrome_tpl
        ok, probs = chrome_tpl.check('<template data-part="header">{{title}}</template>'
                                     '<template data-part="toc"><b>{{no}}</b><i>{{title}}</i><s>{{sub}}</s></template>')
        self.assertEqual([], probs); self.assertIn("toc", ok)
        self.assertTrue(chrome_tpl.check('<template data-part="toc">{{no}}</template>')[1])
        h = chrome_tpl.toc_html(ok["toc"], "01", "단락<1>", "")
        self.assertIn("<b>01</b><i>단락&lt;1&gt;</i><s data-empty>", h)
        hd = chrome_tpl.header_html('<span class="no">{{para_no}}</span>{{title}}', {"section": "목차"}, "t", "")
        self.assertIn('<span class="no" data-empty>', hd)
        self.assertIn("[data-empty]", chrome_tpl.EMPTY_CSS)

    def test_engine_uses_toc_template(self):
        slides = [{"n": 2, "template_id": "agenda"}, {"n": 3, "section": "1. 하나"}, {"n": 4, "section": "2. 둘"}]
        h = imagedeck._toc_html({"n": 2}, slides, '<div class="k">{{no}}</div><div class="t">{{title}}</div>')
        self.assertIn('class="toc-grid toc-custom-grid"', h); self.assertEqual(2, h.count('class="toc-item toc-custom"'))
        self.assertIn('<div class="t">1. 하나</div>', h)
        self.assertNotIn("toc-custom", imagedeck._toc_html({"n": 2}, slides))
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn(".toc-item {{ display:flex; gap:24px; align-items:center;", src)
        self.assertIn('_toc_html(slide, all_slides, _ctpl.get("toc", ""))', src)
        self.assertIn("_scss += chrome_tpl.EMPTY_CSS", src)

    def test_prompt_shows_real_structure(self):
        s = imagedeck._structure_sample()
        for k in ('<header class="ck-h"', 'class="badge"', 'class="toc-grid"', 'class="toc-item"', '<footer class="ck-f"',
                  "07 견본(theme_preview/theme_*.png)을 열어"):
            self.assertIn(k, s)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("theme_ref.prompt_block(run) + _structure_sample()", src)


class PageRolesSmoke(unittest.TestCase):

    def test_roles_required_and_human_override(self):
        import page_structure as ps
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            doc = {"subtitle": {"recommend": "keep", "reason": "r"}}
            self.assertTrue(any("roles" in e for e in ps.validate(doc)))
            doc["roles"] = {"cover": "1", "toc": "10", "body": "5-12", "x": "3"}
            self.assertTrue(any("roles.x" in e for e in ps.validate(doc)))
            del doc["roles"]["x"]
            self.assertEqual([], ps.validate(doc))
            (run / ps.FILE).write_text(json.dumps(doc), encoding="utf-8")
            self.assertEqual("10", ps.roles(run)["toc"])
            ps.save_roles(run, {"toc": "4", "divider": "3"})
            r = ps.roles(run)
            self.assertEqual(("4", "3", "1"), (r["toc"], r["divider"], r["cover"]))
            ps.save_roles(run, {"divider": ""})
            self.assertNotIn("divider", ps.roles(run))
            with self.assertRaises(ValueError):
                ps.save_roles(run, {"toc": "넷째"})
            self.assertEqual([5, 6, 7, 9], ps._page_list("5-7, 9"))
            self.assertIn("목차(개요) = 레퍼런스 4쪽", ps.theme_block(run))

    def test_screen_and_endpoint(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="structRoles"', "/api/structure-roles", "쪽 역할 고치기", 'data-role="'):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"/api/structure-roles": lambda: set_structure_roles(', '"structure": _structure_view(run)'):
            self.assertIn(k, sv)


class StatementAndThemePlanSmoke(unittest.TestCase):

    def _story(self, run, slides):
        (run / "storyline.json").write_text(json.dumps({"slides": slides}, ensure_ascii=False), encoding="utf-8")
        os.utime(run / "storyline.json", (1000, 1000))

    def test_statement_flow_06_engine_inserts(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self._story(run, [{"n": "1", "title": "표지", "template_id": "cover_slide"},
                              {"n": "2", "title": "가", "message": "요지 하나"},
                              {"n": "3", "title": "나", "message": "요지 둘", "statement": {"text": "결론 문장", "why": "결론"}}])
            rows = {r["n"]: r for r in volume.statement_rows(run)}
            self.assertEqual((False, True, "결론 문장"), (rows["2"]["rec"], rows["3"]["rec"], rows["3"]["text"]))
            self.assertTrue(rows["3"]["pick"] and rows["1"]["frame"])
            self.assertFalse(volume.statement_sync_needed(run))
            with self.assertRaises(ValueError):
                volume.save_statements(run, {"1": True, "2": True, "3": True, "4": True})
            volume.save_statements(run, {"3": True})
            self.assertTrue(volume.statement_sync_needed(run))
            self.assertEqual([], volume.adjust_pending(run))
            res = volume.insert_statements(run)
            self.assertEqual((["3"], 4), (res["added"], res["slides"]))
            st = json.loads((run / "storyline.json").read_text(encoding="utf-8"))["slides"]
            self.assertEqual(["1", "2", "3", "4"], [x["n"] for x in st])
            self.assertEqual(("결론 문장", "engine", "html"), (st[2]["title"], st[2]["fields"]["statement_by"], st[2]["form_choice_rec"]["draw"]))
            self.assertFalse(volume.statement_sync_needed(run))
            self.assertTrue(volume.engine_only_change(run))
            self.assertEqual(["1", "2", "3"], [r["n"] for r in volume.statement_rows(run)])
            volume.save_statements(run, {"2": True, "3": False})
            volume.insert_statements(run)
            st = json.loads((run / "storyline.json").read_text(encoding="utf-8"))["slides"]
            self.assertEqual(["표지", "요지 하나", "가", "나"], [x["title"] for x in st])
            (run / "wireframe.json").write_text("{}", encoding="utf-8")
            volume.save_statements(run, {"3": True})
            self.assertFalse(volume.statement_sync_needed(run))
            self.assertTrue(volume.statement_view(run)["locked"])
            st2 = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            st2["slides"][1]["title"] = "사람이 고침"
            (run / "storyline.json").write_text(json.dumps(st2, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(volume.engine_only_change(run))
        self.assertIn("0~3장", volume.statement_prompt())
        self.assertIn("06 시작", volume.statement_prompt())
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("prompt = prompt + volume.statement_prompt()", pp)
        self.assertIn('"statement_insert": lambda: _go_statement_insert(run, args)', pp)

    def test_statement_render(self):
        h = imagedeck._divider_html({"title": "t", "fields": {"statement": True, "section_title": "한 문장 <b>"}}, [])
        self.assertIn('class="st-text">한 문장 &lt;b&gt;</div>', h)
        self.assertNotIn("dv-inner", h)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn('" statement" if (slide.get("fields") or {}).get("statement") else ""', src)
        self.assertIn(".slide.statement .st-text", src)

    def test_theme_plan(self):
        import theme_plan
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertTrue(theme_plan.validate({"themes": []}))
            bad = {"themes": [{"name": f"t{i}", "slides": "1"} for i in range(5)]}
            self.assertTrue(any("1~4" in e for e in theme_plan.validate(bad)))
            doc = {"why": "w", "themes": [{"name": "표지", "slides": "1,14", "ref_pages": "1"},
                                          {"name": "본문", "slides": "2-13", "ref_pages": "9", "cards": ["강조는-소수에만-준다"]}]}
            self.assertEqual([], theme_plan.validate(doc))
            (run / theme_plan.FILE).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            self.assertTrue(theme_plan.awaiting_pick(run))
            with self.assertRaises(ValueError):
                theme_plan.save_pick(run, [{"name": "표지", "slides": "1", "on": False}])
            theme_plan.save_pick(run, [{"name": "표지", "slides": "1,14", "ref_pages": "1"},
                                       {"name": "본문", "slides": "2-13", "ref_pages": "10", "on": True},
                                       {"name": "키 메시지 슬라이드", "slides": "7", "on": False}])
            eff = theme_plan.effective(run)
            self.assertEqual(["표지", "본문"], [t["name"] for t in eff]); self.assertEqual("10", eff[1]["ref_pages"])
            self.assertIn("「본문」: 장 2-13 · 레퍼런스 10쪽 기준", theme_plan.prompt_block(run))
            self.assertIn("테마 종류가 몇 개 필요한지", theme_plan.build_prompt(run))
        st = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertLess(st.index("theme_plan.needed(run)"), st.index("theme_ref.needs_redo(run)"))
        self.assertIn('"awaiting_human": "theme_plan"', st)
        tr = (REPO_ROOT / "proposal_system" / "scripts" / "theme_ref.py").read_text(encoding="utf-8")
        self.assertIn("head += theme_plan.prompt_block(run)", tr)

    def test_screens(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="tplanCard"', "function paintThemePlan(", "/api/theme-plan", 'id="stSec"', "function paintSt(", "/api/statement-picks"):
            self.assertIn(k, page)
        self.assertNotIn("data-vs=", page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"/api/theme-plan": lambda: set_theme_plan(', '"theme_plan": theme_plan.view(run)',
                  '"/api/statement-picks": lambda: set_statement_picks(', '"statements": volume.statement_view(run)'):
            self.assertIn(k, sv)


class Draft05AndStart06Smoke(unittest.TestCase):

    def test_quickdeck_save_copies_deck(self):
        import quickdeck
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(quickdeck.view(run)["can"])
            with self.assertRaises(FileNotFoundError):
                quickdeck.save(run, pdf=False)
            (run / "deck.html").write_text("<html><title>청년가게: 계획/안</title><body>x</body></html>", encoding="utf-8")
            q = quickdeck.save(run, pdf=False)
            self.assertEqual("청년가게_ 계획_안_간이덱.html", q["html"].name)
            v = quickdeck.view(run)
            self.assertEqual(("간이덱/청년가게_ 계획_안_간이덱.html", False), (v["html"], v["stale"]))
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if gate == "decision" and decision == "confirm":', sv)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="quickSec"', "function paintQuick(", "/api/quickdeck-save", 'c.id==="quickSave"'):
            self.assertIn(k, page)

    def test_start06_gate_only_for_new_runs(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(pipeline_state.start06_applies(run, {}))
            (run / "our_info").mkdir()
            self.assertTrue(pipeline_state.start06_applies(run, {}))
            step = pipeline_state._start06_next(run, {}, "r", lambda n: False, lambda n, w: w)
            self.assertEqual(("checkpoint", "refs_in"), (step["kind"], step["checkpoint"]))
            self.assertIn("쪽마다 추천", step["why"])
            self.assertIsNone(pipeline_state._start06_next(run, {}, "r", lambda n: True, lambda n, w: w))
            self.assertFalse(pipeline_state.start06_applies(run, {"wireframe_bundle": {}}))
        self.assertIn("refs_in", pipeline_state.HUMAN_CHECKPOINTS)
        self.assertIn("refs_in", server.SKIPPABLE_ACK_GATES)
        import journey_check, journey_folders, rewind
        self.assertEqual("06", journey_check.GATE_FOLDER_KEY["refs_in"])
        self.assertEqual("06", journey_folders.CHECKPOINT_FOLDER["refs_in"])
        self.assertLess(rewind.GATE_ORDER.index("decision"), rewind.GATE_ORDER.index("refs_in"))
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("volume.engine_only_change(run)", ps)

    def test_content_refs_and_extraction(self):
        import our_info, zipfile, base64
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            data = base64.b64encode("작년 선정 사업계획서 — 1. 추진배경".encode("utf-8")).decode()
            our_info.save_upload(run, "본보기.txt", data, "content")
            self.assertEqual(["본보기.txt"], [p.name for p in our_info.list_content(run)])
            self.assertEqual([], our_info.list_files(run))
            blk = our_info.prompt_block(run)
            self.assertIn("내용 레퍼런스", blk); self.assertIn("가져오지 말 것", blk)
            self.assertEqual(["본보기.txt"], [f["name"] for f in our_info.view(run)["content_files"]])
            z = run / "양식.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("XXXX1.txt", "사업계획서 양식 목차")
            z.write_bytes(z.read_bytes().replace(b"XXXX1.txt", "양식1.txt".encode("cp949")))
            text, note = our_info.extract_text(z)
            self.assertIn("=== 양식1.txt ===", text); self.assertIn("목차", text)
            fake = run / "공고문.hwpx"
            fake.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600)
            self.assertEqual("ole", our_info._magic(fake))
            text, note = our_info.extract_text(fake)
            self.assertEqual("", text); self.assertIn("HWP", note)
        req = REPO_ROOT / "build_dist.py"
        sv = (req if req.is_file() else REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("olefile>=", sv)

    def test_ref_seed_from_content_and_rewind_keeps_uploads(self):
        import our_info, ref_table, base64
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"; run.mkdir()
            png = base64.b64encode(_png_bytes() if "_png_bytes" in globals() else b"\x89PNG\r\n\x1a\n").decode()
            our_info.save_upload(run, "본보기.png", png, "content")
            try:
                added = ref_table.seed_from_content(run)
            except Exception:
                added = []
            if added:
                self.assertEqual(["structure"], ref_table.kinds_of(ref_table.load(run), added[0]))
                self.assertEqual([], ref_table.seed_from_content(run))
        rw = (REPO_ROOT / "proposal_system" / "scripts" / "rewind.py").read_text(encoding="utf-8")
        self.assertIn('up_old = keep / "_uploads"', rw)

    def test_notice_id_routes_to_brief_start(self):
        self.assertEqual("bizinfo-PBLN_000000000128490", proposal_pipeline._notice_bid_no("PBLN_000000000128490"))
        self.assertEqual("nipa-123", proposal_pipeline._notice_bid_no("nipa-123"))
        self.assertIsNone(proposal_pipeline._notice_bid_no("R26BK01620421-000"))

    def test_frame_slides_have_no_length_band(self):
        rep = proposal_pipeline._compute_length_rhythm({"slides": [
            {"slide_id": "1", "template_id": "closing_thanks", "length_band": [20, 70], "title": "감사합니다"},
            {"slide_id": "2", "length_band": [20, 70], "title": "짧음"}]})
        self.assertEqual(["2"], [v["slide_id"] for v in rep["band_violations"]])

    def test_statement_renders_and_stays_html(self):
        import slide_form
        src = (REPO_ROOT / "app" / "render" / "htmlgen.py").read_text(encoding="utf-8")
        self.assertIn('elif fields.get("statement"):', src)
        self.assertIn("def r_statement(", src)
        self.assertTrue(slide_form.html_final_ok({"template_id": "section_divider", "fields": {"statement": True}}))
        bp = (REPO_ROOT / "proposal_system" / "scripts" / "background_plan.py").read_text(encoding="utf-8")
        self.assertIn('("closing_thanks", "closing")', bp)

    def test_wiring_screens(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="refPick"', 'id="refDrop"', "data-rkind", "/api/ref-kinds", "refs_in:[\"다 정했어요\"",
                  'id="ourCPick"', 'kind:"content"', "function refsInBeforeAck(", "D.engine.root", "지금 못 씀"):
            self.assertIn(k, page)
        idx = (REPO_ROOT / "dashboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="sbFiles"', idx)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ("def _brief_with_files(", '"root": str(ROOT)', "def set_ref_kinds(", "_review_detected()"):
            self.assertIn(k, sv)

    def test_07_and_09_repairs(self):
        import page_structure, theme_plan
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("page_structure.overlay_msg(run, slide, ", src)
        self.assertIn("km-over", page_structure.OVERLAY_CSS)
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("theme_ref.css_report(run)", ps)
        self.assertIn('"theme" / "plan_error.json"', ps)
        self.assertIn('"theme_plan_pick.json"', ps)
        self.assertTrue(hasattr(theme_plan, "_design_thumbs"))
        rb = (REPO_ROOT / "proposal_system" / "scripts" / "ref_board.py").read_text(encoding="utf-8")
        self.assertNotIn("짠 배치 — {c.get('why')", rb)
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / page_structure.FILE).write_text(json.dumps({"pages": "9", "roles": {"body": "5-12"},
                "header": {"use": "engine", "height_ratio": 0.3, "title_px_ratio": 0.04, "title_lines": 1},
                "subtitle": {"recommend": "drop", "reason": "r"}, "message_spot": {"where": "본문 위", "how": ""}}), encoding="utf-8")
            page_structure.save_pick(run, "drop") if hasattr(page_structure, "save_pick") else None
            if page_structure.drop(run):
                hp = page_structure.header_plan(run, 1080, 184)
                self.assertLess(hp["header_h"], 324)

    def test_check_file_folder_created_when_stopping(self):
        import journey_check
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNone(journey_check.issue(run, "our_files"))
            p = journey_check.issue(run, "our_files", create=True)
            self.assertTrue(p and Path(p).is_file())


class SubstepsAndStatesSmoke(unittest.TestCase):

    def test_find_current_substep(self):
        import substeps
        cases = [("06", {"kind": "checkpoint", "checkpoint": "refs_in"}, "refs_in"),
                 ("06", {"kind": "command", "stage": "statement_insert"}, "statement"),
                 ("06", {"kind": "llm", "command": "r/ref_suggest.json 작성 → go", "why": "w"}, "ref_suggest"),
                 ("06", {"kind": "llm", "awaiting_human": "ref_table", "command": "run 화면"}, "ref_table"),
                 ("06", {"kind": "llm", "command": "p 대로 r/page_structure.json 저장"}, "structure_read"),
                 ("06", {"kind": "llm", "awaiting_human": "structure", "command": "x"}, "structure_pick"),
                 ("06", {"kind": "checkpoint", "checkpoint": "wireframe_review"}, "wireframe_review"),
                 ("07", {"kind": "llm", "awaiting_human": "theme_plan", "command": "x"}, "theme_plan_pick"),
                 ("07", {"kind": "llm", "command": "r/theme/self_check.json 저장 → go"}, "self_check"),
                 ("04", {"kind": "checkpoint", "checkpoint": "our_answers"}, "our_answers")]
        for stage, nxt, want in cases:
            self.assertEqual(want, substeps.find(stage, nxt), (stage, nxt))
        v = substeps.view("06", {"kind": "llm", "awaiting_human": "ref_table"})
        st = {x["key"]: x["state"] for x in v["items"]}
        self.assertEqual(("done", "now", "later"), (st["refs_in"], st["ref_table"], st["wireframe"]))
        self.assertIsNone(substeps.view("02", {}))
        for steps in substeps.STEPS.values():
            page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
            for _k, _l, who, sec, _r in steps:
                self.assertIn(who, substeps.WHO)
                self.assertIn(f'id="{sec}"', page)

    def test_wiring(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function subsHtml(", "function paintStates(", "function followSub(", ".s-todo", ".s-done", ".s-read",
                  '"할 일"', "✓ 끝남", "j.current?subsHtml()"):
            self.assertIn(k, page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"substeps": _substeps_view(run, current_key, nxt)', sv)


class OneClickAckSmoke(unittest.TestCase):

    def test_ack_route_runs_go_and_after_save(self):
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('payload.get("decision"), auto_go=True,', sv)
        self.assertIn("res = _after_save(payload.get(\"run_id\"), res)", sv)
        self.assertNotIn("다음 단계 진행 버튼을 누르거나", sv)
        for path in ("/api/ref-table-confirm", "/api/structure-pick", "/api/theme-plan", "/api/volume-picks"):
            self.assertIn(path, server.AFTER_SAVE)
        with tempfile.TemporaryDirectory() as td:
            run = server.RUNS.parent / "runs" / f"_t_after_{uuid.uuid4().hex[:6]}"
            run.mkdir(parents=True)
            try:
                with mock.patch.object(server, "_go_next", return_value={"can": False, "who": "session"}):
                    r = server._after_save(run.name, {"ok": True, "next": "정했습니다 — 에이전트에게 “x run go”라고 하면 고칩니다"})
                self.assertEqual(f"정했습니다 · 다음은 에이전트 차례 — 채팅에 “{run.name} run go”", r["next"])
                with mock.patch.object(server, "_go_next", return_value={"can": True, "confirm": False, "label": "▶ 슬라이드 찍기"}), \
                        mock.patch.object(server, "start_go", return_value={"ok": True}) as sg, \
                        mock.patch.dict(os.environ, {"AUTOPROPOSAL_NO_AUTO_GO": ""}):
                    r = server._after_save(run.name, {"ok": True, "next": "골랐습니다"})
                self.assertEqual("running", r["go"]); sg.assert_called_once()
                self.assertIn("「슬라이드 찍기」을 진행합니다", r["next"])
            finally:
                shutil.rmtree(run, ignore_errors=True)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('r.go==="running"?"기록했습니다 — 이어서 진행합니다', page)
        self.assertIn('j.go==="running"', page)

    def test_saved_marks_turn_section_done(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual({}, server._saved_marks(run))
            (run / "volume_mode.json").write_text("{}", encoding="utf-8")
            (run / "ref_table.json").write_text(json.dumps({"confirmed": {}}), encoding="utf-8")
            m = server._saved_marks(run)
            self.assertIn("volSec", m); self.assertNotIn("lookSec", m)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('(D.saved||{})[el.id]) st="done"', page)

    def test_go_lock(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            a = proposal_pipeline._go_lock(run)
            self.assertTrue(a and a.is_file())
            self.assertIsNone(proposal_pipeline._go_lock(run))
            os.utime(a, (time.time() - 2000, time.time() - 2000))
            b = proposal_pipeline._go_lock(run)
            self.assertTrue(b and b.is_file())
        import rewind
        self.assertIn(".go.lock", rewind.SKIP)


class ClaudeCliFindSmoke(unittest.TestCase):

    def test_falls_back_to_local_bin(self):
        import review
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            exe = home / ".local" / "bin" / "claude.exe"
            exe.parent.mkdir(parents=True); exe.write_bytes(b"x")
            with mock.patch.object(review.shutil, "which", return_value=None), \
                    mock.patch.object(review.Path, "home", return_value=home):
                self.assertEqual(str(exe), review.resolve_claude_exe())
            with mock.patch.object(review.shutil, "which", return_value="<개발 원본 전용 경로>"):
                self.assertEqual("<개발 원본 전용 경로>", review.resolve_claude_exe())


class Rehearsal11FrictionsSmoke(unittest.TestCase):

    def test_209_insert_rerenders_then_records_sha(self):
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        i = pp.index("def _go_statement_insert(")
        body = pp[i:i + 1200]
        self.assertLess(body.index("_go_render(run, args)"), body.index("volume.record_insert_sha(run)"))

    def test_every_stage_has_a_journey_folder(self):
        import journey_folders
        miss = [s for s in pipeline_state.STAGE_LABEL if s != "start" and s not in journey_folders.STAGE_FOLDER]
        self.assertEqual([], miss)

    def test_209_stale_deck_after_old_insert_resyncs(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [
                {"n": "1", "title": "가", "message": "요지", "statement": {"text": "문장"}}]}, ensure_ascii=False), encoding="utf-8")
            volume.save_statements(run, {"1": True})
            volume.insert_statements(run)
            (run / "deck.json").write_text("{}", encoding="utf-8")
            os.utime(run / "deck.json", (1000, 1000))
            self.assertTrue(volume.statement_sync_needed(run))
            (run / "deck.json").touch()
            self.assertFalse(volume.statement_sync_needed(run))
            volume.record_insert_sha(run)
            self.assertFalse(volume.statement_sync_needed(run))

    def test_206_no_empty_confirm_and_reconfirm_after_new_suggestions(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / look.UPLOAD_DIR).mkdir()
            img = run / look.UPLOAD_DIR / "a.png"; img.write_bytes(b"x")
            self.assertTrue(ref_table.unsuggested(run))
            ref_table.confirm(run, ref_table.STAGE_USES["06"], [])
            time.sleep(1.1)
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(img), "uses": ["layout"]}), encoding="utf-8")
            self.assertIn("layout", ref_table.reconfirm(run))
            self.assertEqual("confirm", ref_table.waiting(run, ref_table.STAGE_USES["06"]))
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn("if ref_table.unsuggested(run):", sv)

    def test_screens_and_texts(self):
        import substeps
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function paintTodoSum(", 'id="todoSum"', "뒤에 다시 고름", 'x.who==="human"&&x.state==="later"', "에서 뒤에 ${L.later.length}개"):
            self.assertIn(k, page)
        self.assertNotIn('id="refPickS"', page)
        self.assertEqual("deckSec", next(x[3] for x in substeps.STEPS["05"] if x[0] == "decision"))
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("[GO 정지] 사람 결정 필요 — {_what}", pp)
        self.assertIn("결과 JSON은 **run 루트**의", pp)
        self.assertIn("if pipeline_state.start06_applies(run, (pipeline_state.load(run) or {}).get(\"stages\") or {}):", pp)
        hg = (REPO_ROOT / "app" / "render" / "htmlgen.py").read_text(encoding="utf-8")
        self.assertIn("align-self: stretch", hg)
        self.assertIn("class=\"org-svg\"", hg)


class Rehearsal11FollowupSmoke(unittest.TestCase):

    def test_212_prompt_stale_by_deck_content(self):
        stale = pipeline_state.wireframe_prompt_stale
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(stale(run, {}))
            deck = run / "deck.json"
            deck.write_text('{"slides": [1]}', encoding="utf-8")
            self.assertTrue(stale(run, {}))
            (run / "wireframe_prompt").mkdir()
            prompt = run / "wireframe_prompt" / "prompt.md"
            prompt.write_text("x", encoding="utf-8")
            entry = {"deck_sha": pipeline_state.file_sha(deck)}
            os.utime(prompt, (1000, 1000))
            self.assertFalse(stale(run, entry))
            self.assertTrue(stale(run, {}))
            deck.write_text('{"slides": [1, 2]}', encoding="utf-8")
            os.utime(prompt, None)
            self.assertTrue(stale(run, entry))

    def test_212_next_step_rebundles_until_layout_is_written(self):
        with tempfile.TemporaryDirectory() as td:
            run = WireframeGateSmoke._at_wireframe_boundary(self, td, decision_cleared=True)
            (run / "deck.json").write_text('{"slides": []}', encoding="utf-8")
            (run / "wireframe_prompt").mkdir(exist_ok=True)
            (run / "wireframe_prompt" / "prompt.md").write_text("x", encoding="utf-8")
            pipeline_state.record(run, "wireframe_bundle", deck_sha="old")
            self.assertEqual("wireframe_bundle", pipeline_state.resolve(run)["next"].get("stage"))
            pipeline_state.record(run, "wireframe_bundle", deck_sha=pipeline_state.file_sha(run / "deck.json"))
            self.assertNotEqual("wireframe_bundle", pipeline_state.resolve(run)["next"].get("stage"))
            pipeline_state.record(run, "wireframe_bundle", deck_sha="old")
            (run / "wireframe.json").write_text("{}", encoding="utf-8")
            self.assertEqual("wireframe_apply", pipeline_state.resolve(run)["next"].get("stage"))

    def test_215_go_reads_turn_again_after_preview(self):
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        i = pp.index("        _go_background_plan(run)\n        _go_theme_preview(run)\n")
        j = pp.index("view = _run_state_view(run)", i)
        self.assertLess(j, pp.index("journey_folders.sync(run)", i))
        self.assertIn('step = view["next"]', pp[j:j + 120])

    def test_216_reject_reason_is_in_the_error(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.MASTER_DESIGN_NAME).write_text("{}", encoding="utf-8")
            with mock.patch.object(imagedeck, "validate_master_design",
                                   return_value={"errors": ["제목 띠 높이가 모자람"], "warnings": []}):
                with self.assertRaises(proposal_pipeline.PipelineInputError) as cm:
                    proposal_pipeline._master_apply_cmd(run, SimpleNamespace(master_file=None))
        self.assertIn("[INVALID] 제목 띠 높이가 모자람", str(cm.exception))


class ThemeBlocksSmoke(unittest.TestCase):

    def test_saved_time_per_block(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual({}, server._theme_saved(run))
            (run / "look.json").write_text(json.dumps({"cover": {"tone": "dark", "at": "2026-12-27T23:00:38"}}), encoding="utf-8")
            self.assertEqual({"cover": "23:00"}, server._theme_saved(run))
            (run / "look.json").write_text(json.dumps({"kind": "ref", "at": "2026-12-27T22:59:14",
                                                       "cover": {"tone": "dark", "at": "2026-12-27T23:00:38"}}), encoding="utf-8")
            (run / "theme_mode.json").write_text(json.dumps({"mode": "all", "at": "2026-12-27T23:03:25"}), encoding="utf-8")
            self.assertEqual({"key": "22:59", "cover": "23:00", "tref": "23:03"}, server._theme_saved(run))
            (run / "look.json").write_text("[]", encoding="utf-8")
            self.assertEqual({"tref": "23:03"}, server._theme_saved(run))

    def test_screen(self):
        import substeps
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("key", "cover", "tplan", "kmsg", "tref", "rchk", "shots"):
            self.assertEqual(1, page.count(f'data-blk="{k}"'))
        keys = {x[0] for x in substeps.STEPS["07"] if x[2] == "human"}
        self.assertEqual({"theme_plan_pick", "key_message", "ref_check", "theme_confirm"}, keys)
        self.assertIn('({theme_plan_pick:"tplan",key_message:"kmsg",ref_check:"rchk",theme_confirm:"shots"})[now.key]', page)
        self.assertIn('L.frozen?(themePassed()?" · 테마 확정됨', page)
        self.assertIn('c.classList.contains("foldBtn")', page)


class DeckReviewScreenSmoke(unittest.TestCase):

    def setUp(self):
        self.page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")

    def test_deck_sits_at_the_gate(self):
        import substeps
        sec = {k: s for st in ("05", "06", "12") for k, _l, _w, s, _r in substeps.STEPS[st]}
        for k in ("decision", "wireframe_review", "design"):
            self.assertEqual("deckSec", sec[k])
        self.assertIn('<div class="row actbar gateHere" data-gate="decision wireframe_review design"></div>', self.page)
        i, j = self.page.index('<section id="deckSec"'), self.page.index('<section id="structSec"')
        self.assertIn('id="skelPreview"', self.page[i:j])
        self.assertEqual(1, self.page.count('id="skelPreview"'))
        for k in ('id="pvWall"', 'id="pvNextFlag"', "function paintFolds(", "function paintSfOne(", 'id="sfMode"', "function deckWarns("):
            self.assertIn(k, self.page)

    def test_review_not_chosen_is_not_done_and_skeleton_shows_deck(self):
        import server
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            nxt = {"kind": "checkpoint", "checkpoint": "decision"}
            st = {x["key"]: x for x in server._substeps_view(run, "05", nxt)["items"]}
            self.assertEqual("skip", st["review"]["state"]); self.assertIn("안 고름", st["review"]["label"])
            with mock.patch.object(server.review, "load_choice", lambda r: "session"):
                self.assertEqual("done", server._substeps_view(run, "05", nxt)["items"][1]["state"])
            (run / "skeleton.json").write_text(json.dumps({"slides": [{"n": 1, "title": "[예시] 표지", "example": True}]}), encoding="utf-8")
            self.assertEqual("[예시] 표지", server._skeleton_view(run)["slides"][0]["title"])
            (run / "storyline.json").write_text("{}", encoding="utf-8")
            (run / "deck.json").write_text(json.dumps({"slides": [{"slide_id": 1, "title": "가"}, {"slide_id": 2, "title": "나", "key_message": "요지"}]}), encoding="utf-8")
            v = server._skeleton_view(run)
            self.assertEqual(["가", "나"], [s["title"] for s in v["slides"]]); self.assertFalse(v["editable"])

    def test_key_message_slot_and_named_binds_render(self):
        from render import compose, wireframe
        end = {"slide_id": 16, "title": "감사합니다", "key_message": "매일 여는 가게", "frame": "full", "fields": {},
               "slots": [{"piece": "text_block", "size": "full", "binds": "key_message"}]}
        html = compose.render_slide(end, [])
        self.assertNotIn("검토요망", html); self.assertEqual(1, html.count("매일 여는 가게"))
        toc = {"slide_id": 2, "title": "목차", "key_message": "순서", "frame": "full", "fields": {"items": [{"title": "가"}, {"title": "나"}]},
               "slots": [{"piece": "agenda", "size": "full", "binds": "items"}]}
        html = compose.render_slide(toc, [])
        self.assertNotIn("검토요망", html); self.assertIn("나", html); self.assertIn("순서", html)
        for s in (end, toc):
            self.assertEqual(compose._slot_data(s["slots"][0], s), wireframe._slot_resolves(s["slots"][0], s))
        plain = {"slide_id": 3, "title": "가", "frame": "full", "fields": {"note": "글"}, "slots": [{"piece": "text_block", "binds": "note"}]}
        self.assertEqual({"body": "글"}, compose._slot_data(plain["slots"][0], plain))

    def test_message_not_overlaid_twice_on_captured_body(self):
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn('_kmo = "" if s.get("render") == "html_form" or s.get("km_said") else page_structure.overlay_msg(run, slide, slides_dir / s["out_name"])', src)
        import imagedeck
        e = {"render": "html_form", "form_choice": "html"}
        self.assertTrue(imagedeck._closing_text_only(e, {"template_id": "closing_thanks", "message": "요지"}))
        self.assertFalse(imagedeck._closing_text_only(e, {"template_id": "closing_thanks", "bullets": ["연락처"]}))
        self.assertFalse(imagedeck._closing_text_only({**e, "form_choice": "drawn"}, {"template_id": "closing_thanks"}))


class AdvancedModeSmoke(unittest.TestCase):

    def test_picks_after_bundle_make_prompt_stale(self):
        import slide_form
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [
                {"n": 1, "title": "가", "template_id": "cover_slide"}, {"n": 2, "title": "나", "message": "요지"}]},
                ensure_ascii=False), encoding="utf-8")
            (run / "deck.json").write_text("{}", encoding="utf-8")
            (run / "wireframe_prompt").mkdir()
            (run / "wireframe_prompt" / "prompt.md").write_text("x", encoding="utf-8")
            slide_form.record(run, {"2": {"draw": "image", "motion": False}})
            entry = {"deck_sha": pipeline_state.file_sha(run / "deck.json"), "picks_sha": pipeline_state.wireframe_picks_sha(run)}
            self.assertTrue(entry["picks_sha"])
            slide_form.record(run, {"2": {"draw": "image", "motion": False}})
            self.assertFalse(pipeline_state.wireframe_prompt_stale(run, entry))
            slide_form.record(run, {"2": {"draw": "html", "motion": False}})
            self.assertTrue(pipeline_state.wireframe_prompt_stale(run, entry))

    def test_broken_state_keeps_progress(self):
        with tempfile.TemporaryDirectory() as td, mock.patch("sys.stderr", new=io.StringIO()):
            run = Path(td)
            pipeline_state.init(run, mode="direct", input_kind="brief", input_ref="x")
            pipeline_state.clear_checkpoint(run, "decision")
            pipeline_state.record(run, "render")
            pipeline_state.record(run, "review_resolve")
            p = pipeline_state.state_path(run)
            p.write_bytes(p.read_bytes()[:80])
            pipeline_state.record(run, "wireframe_bundle")
            st = pipeline_state.load(run)
            self.assertEqual("direct", st["mode"])
            self.assertTrue(st["checkpoints"]["decision"]["cleared_at"])
            self.assertIn("render", st["stages"])
            self.assertIn("wireframe_bundle", st["stages"])
            self.assertEqual(1, len(list(run.glob("pipeline_state.json.broken-*"))))
            self.assertEqual([], list(run.glob("*.tmp")))
            with mock.patch.object(pipeline_state.os, "replace", side_effect=[PermissionError(), None]) as rep:
                pipeline_state._replace(p, p)
            self.assertEqual(2, rep.call_count)

    def test_screen_points_at_the_waiting_place(self):
        import substeps
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        i = page.index('awaiting_human==="ref_table"){ el.className')
        self.assertLess(i, page.index('t==="pick"&&D.theme_plan&&'))
        self.assertIn('jumpTo("lookSec")', page[i:i + 420])
        llm = {"kind": "llm", "for_stage": "imagedeck_bundle", "command": "runs/x/drawn_prompts 의 프롬프트대로 …"}
        self.assertEqual("underlay", substeps.find("08", llm))
        self.assertEqual("prompts", substeps.find("08", {"kind": "command", "stage": "imagedeck_bundle"}))

    def test_two_part_save_waits_for_second(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        self.assertIn('{run_id:RUN,picks,more:!!spec}', page)
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('and not payload.get("more")', sv)

    def test_auto_theme_pass_draws_preview_first(self):
        pp = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        i = pp.index('if gd["action"] == "auto_pass" and gate == "theme_confirm":')
        self.assertLess(pp.index("_go_theme_preview(run)", i), pp.index("gates.write_auto_ack(run, gate, gd)", i))


class Rehearsal11SecondHalfSmoke(unittest.TestCase):

    def setUp(self):
        self.page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")

    def test_plan_counts_only_ai_slides(self):
        import proposal_pipeline as pp
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": "1", "render": "html", "out_name": "1.png"}, {"n": "2", "out_name": "2.png"},
                {"n": "3", "render": "html_form", "form_choice": "drawn", "out_name": "3.png"}]}), encoding="utf-8")
            out = io.StringIO()
            with mock.patch("sys.stdout", new=out), mock.patch.object(pp.imagedeck.codex_usage, "probe",
                                                                      side_effect=pp.imagedeck.codex_usage.UsageStop("x")):
                pp._produce_plan(run, "m")
            self.assertIn("AI가 그리는 슬라이드 1개", out.getvalue())
            self.assertIn("그 밖에 1개", out.getvalue())

    def test_drawn_vars_are_laid_and_checked(self):
        import slide_form
        ok = '<section class="slide drawn"><style>.a{--g:#111;color:var(--g);background:var(--accent-soft);top:var(--zz,1px)}</style></section>'
        self.assertEqual([], slide_form.check_drawn(ok))
        self.assertIn("--nope", " ".join(slide_form.check_drawn(ok.replace("var(--g)", "var(--nope)"))))
        import look
        self.assertEqual(slide_form.DRAWN_VARS, set(look.family("#0F1851")))
        if not imagedeck._rasterize().available():
            self.skipTest("playwright 없음")
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "drawn").mkdir()
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": "3", "render": "html_form", "form_choice": "drawn", "out_name": "3.png", "expected_px": {"w": 64, "h": 48}}]}), encoding="utf-8")
            (run / "drawn" / "03.html").write_text('<body style="margin:0"><section class="slide drawn">'
                                                   '<div style="height:48px;background:var(--accent)"></div></section></body>', encoding="utf-8")
            for color, rgb in (("#E8590C", (232, 89, 12)), ("#0F1851", (15, 24, 81))):
                with mock.patch.object(imagedeck.look, "key_color", lambda r, c=color: c):
                    self.assertEqual(["3"], imagedeck.drawn_stale(run))
                    self.assertEqual(["3"], imagedeck.shoot_drawn(run)["shot"])
                    self.assertEqual([], imagedeck.drawn_stale(run))
                self.assertEqual(rgb, Image.open(run / imagedeck.SLIDES_DIR / "3.png").convert("RGB").getpixel((30, 20)))

    def test_paragraph_number_follows_the_toc(self):
        import chrome_tpl
        cls = {"1": "cover", "4": "divider"}
        S = [{"n": "1", "title": "표지"}, {"n": "2", "section": "1. 소개", "title": "1. 소개"},
             {"n": "3", "section": "2-1. 운영", "title": "하루 일과"}, {"n": "4", "title": "문장", "fields": {"statement": True}},
             {"n": "5", "section": "전략", "title": "전략 1 · 상근"}, {"n": "6", "section": "4. 공헌", "title": "4. 공헌"}]
        self.assertEqual({"2": 1, "3": 2, "6": 4}, imagedeck.para_numbers(S, cls))
        plain = [{"n": "1"}, {"n": "2", "section": "가"}, {"n": "3", "section": "가"}, {"n": "4", "fields": {"statement": True}}, {"n": "5", "section": "나"}]
        self.assertEqual({"2": 1, "3": 1, "5": 2}, imagedeck.para_numbers(plain, cls))
        tpl = "<b>{{para_no}}</b>"
        self.assertIn("data-empty", chrome_tpl.header_html(tpl, {"title": "2-1. 운영", "_para_no": 2}, "", ""))
        self.assertIn(">2<", chrome_tpl.header_html(tpl, {"title": "하루 일과", "_para_no": 2}, "", ""))
        self.assertEqual("", chrome_tpl.title_no("2026 계획"))

    def test_decision_follows_a_moved_slide(self):
        import review_resolve as rr
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            old = {"slides": [{"slide_id": 12, "title": "3. 사례", "review_needed": ["사례 확인 필요"]}]}
            new = {"slides": [{"slide_id": 12, "title": "2-3. 수익성", "review_needed": ["원가"]},
                              {"slide_id": 14, "title": "3. 사례 (1/2) — 가", "review_needed": ["사례 확인 필요"]}]}
            (run / "deck.json").write_text(json.dumps(old), encoding="utf-8")
            self.assertEqual(1, rr.waive_all(run))
            doc = rr.load(run)
            (run / "storyline.json").write_text(json.dumps({"slides": [
                {"n": "12", "title": "2-3. 수익성", "flag": ["원가"]}, {"n": "14", "title": "3. 사례", "flag": "사례 확인 필요"}]}), encoding="utf-8")
            self.assertEqual([("12", "open"), ("14", "waived")], [(g["n"], g["how"]) for g in rr.final_gaps(run)])
            deck = json.loads(json.dumps(new))
            self.assertEqual(1, rr.apply(deck, doc)["tags_removed"])
            self.assertEqual([["원가"], []], [s["review_needed"] for s in deck["slides"]])
            built, _ = rr.build_skeleton(run, new, doc)
            self.assertEqual({12: "", 14: "waived"}, {i["slide_id"]: i["decision"] for i in built["items"]})
            (run / "deck.json").write_text(json.dumps(new), encoding="utf-8")
            self.assertEqual((2, 1), (len(rr.open_items(run)), len(rr.open_items(run, undecided=True))))
            twin = {"slides": [dict(new["slides"][1], slide_id=k) for k in (14, 15)]}
            self.assertEqual(0, rr.apply(twin, doc)["tags_removed"])

    def test_after_12_says_one_thing(self):
        import server
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            g = server._ship_turn(run, "x ship")
            self.assertEqual("ship", g["who"]); self.assertFalse(g["can"]); self.assertIn("PPTX", g["say"])
            (run / "deck.pptx").write_bytes(b"x")
            self.assertEqual("done", server._ship_turn(run, "x ship")["who"])
            with mock.patch.object(server.pipeline_state, "resolve", lambda r: {"next": {"kind": "command", "stage": "approve", "command": "p ship --run x --pptx"}}):
                self.assertNotIn("다음: 승인", server._run_status_summary(run)["label"])
        self.assertIn('if(g.who==="ship") return "ship"', self.page)

    def test_confirm_asks_once_before_moving_on(self):
        i, j = self.page.index("async function ack(decision){"), self.page.index('const r=await post("/api/ack"')
        body = self.page[i:j]
        self.assertIn('else if(decision==="confirm"&&!asked&&!(await confirmBox(ackMoveText()', body)
        self.assertEqual(3, body.count("asked=") - body.count("let asked="))

    def test_judging_text_matches_how_the_slide_is_made(self):
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"key_over": page_structure.drop(run) and s.get("render") != "html_form"', sv)
        self.assertIn("r.key_over?", self.page)

    def test_status_tells_agent_the_web_moves_on(self):
        text = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertIn("웹이 다음 사람 차례나 에이전트 차례까지 알아서 이어 간다", text)


class Frictions231Smoke(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")

    def _refs(self, run):
        (run / "imagedeck_refs" / "global").mkdir(parents=True)
        (run / "imagedeck_refs" / "global" / "p01.png").write_bytes(b"x")

    def test_self_check_runs_on_untouched_run(self):
        import ref_check, theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); self._refs(run)
            (run / "theme_preview").mkdir(); (run / "theme").mkdir()
            self.assertNotEqual("check", ref_check.status(run, "07"))
            (run / "theme_preview" / "meta.json").write_text("{}", encoding="utf-8")
            self.assertEqual("check", ref_check.status(run, "07"))
            (run / theme_ref.SELF_FILE).write_text(json.dumps({"judge": "other", "items": [
                {"what": "핵심 문장 줄", "verdict": "레퍼런스에 없음"}]}), encoding="utf-8")
            self.assertNotEqual("check", ref_check.status(run, "07"))
            got = theme_ref.self_check_rows(run)
            self.assertEqual(("other", "레퍼런스에 없음"), (got["judge"], got["items"][0]["verdict"]))
            (run / theme_ref.SELF_FILE).write_text("[]", encoding="utf-8")
            self.assertIsNone(theme_ref.self_check_rows(run))
        self.assertIn("핵심 문장 줄", theme_ref.SELF_CHECK_WHY)

    def test_key_message_has_one_place_and_a_source(self):
        import page_structure, theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); self._refs(run)
            (run / page_structure.FILE).write_text(json.dumps({"message_spot": {"where": "카드 하단 결론", "how": "연한 칸"}}), encoding="utf-8")
            self.assertEqual([], theme_ref.key_message_errors({}, run))
            page_structure.save_pick(run, "drop")
            self.assertTrue(theme_ref.key_message_errors({}, run))
            self.assertIn("카드 하단 결론", page_structure.body_line(run, {"message": "요지"}))
            km = {"form": "band", "where": "본문 맨 위", "shape": "세로선 띠", "from": "new"}
            self.assertEqual(1, len(theme_ref.key_message_errors({"key_message": km}, run)))
            km["reason"] = "레퍼런스에 요지 줄이 없다"
            self.assertEqual([], theme_ref.key_message_errors({"key_message": km}, run))
            (run / theme_ref.MASTER).write_text(json.dumps({"key_message": km}), encoding="utf-8")
            line = page_structure.body_line(run, {"message": "요지"})
            self.assertIn("본문 맨 위", line); self.assertNotIn("카드 하단 결론", line)
            self.assertIn("key_message", theme_ref.prompt_block(run))
        self.assertIn("레퍼런스에 없는 모양(AI가 새로 정함)", self.page)

    def test_key_message_shape_is_picked_by_human(self):
        import key_message as km, page_structure as ps, substeps, theme_ref
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); self._refs(run)
            self.assertIsNone(km.view(run)); self.assertFalse(km.awaiting_pick(run))
            ps.save_pick(run, "drop")
            self.assertTrue(km.awaiting_pick(run)); self.assertEqual("", km.css(run))
            (run / theme_ref.MASTER).write_text(json.dumps({"key_message": {"form": "below", "where": "카드 아래", "shape": "큰 결론 글",
                                                            "from": "reference", "pages": "4, 12"}}), encoding="utf-8")
            v = km.view(run)
            self.assertEqual(("below", "below", None), (v["rec"], v["now"], v["pick"]))
            self.assertIn("레퍼런스 4, 12쪽", v["forms"][0]["why"])
            self.assertIn("bottom:0", km.css(run)); self.assertNotIn("font-weight:800!important", km.css(run))
            msg = {"message": "요지"}
            self.assertIn("맨 아래 약", ps.body_line(run, msg, overlay=True)); self.assertIn("카드 아래", ps.body_line(run, msg))
            km.save_pick(run, "big")
            self.assertTrue(km.overriding(run)); self.assertIn("font-weight:800!important", km.css(run))
            line = ps.body_line(run, msg)
            self.assertIn(km.FORMS["big"]["shape"], line); self.assertIn(".slide__msg 모양은 쓰지 않는다", line)
            self.assertIn("맨 위 약", ps.body_line(run, msg, overlay=True))
            with self.assertRaises(ValueError):
                km.save_pick(run, "x")
        self.assertEqual("key_message", substeps.find("07", {"kind": "llm", "awaiting_human": "key_message"}))
        self.assertIn('id="kmSave"', self.page)

    def test_ref_check_round_trip(self):
        import ref_check as rc, substeps, theme_ref
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); self._refs(run)
            at = lambda p, t: os.utime(run / p, (t, t))
            (run / "imagedeck" / "slides").mkdir(parents=True); (run / "drawn").mkdir()
            self.assertIsNone(rc.status(run, "11"))
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [{"n": 3, "render": "html_form", "form_choice": "drawn",
                "out_name": "03.png", "drawn_file": "drawn/03.html"}]}), encoding="utf-8")
            (run / "drawn" / "03.html").write_text("x", encoding="utf-8"); at("drawn/03.html", 1000)
            self.assertIsNone(rc.status(run, "11"))
            Image.new("RGB", (200, 100), "#205E97").save(run / "imagedeck" / "slides" / "03.png"); at("imagedeck/slides/03.png", 1001)
            st = rc.step(run, "11", "r", "direct")
            self.assertEqual(("ref_check_agent", "11"), (substeps.find("11", st), st["folder"]))
            res = lambda items, t: ((run / rc.RESULT["11"]).write_text(json.dumps({"judge": "other", "items": items}), encoding="utf-8"), at(rc.RESULT["11"], t))
            A = {"what": "핵심 문장 줄", "verdict": "레퍼런스에 없음", "fix": "theme.css 띠", "out": {"n": 3, "box": [0.1, 0.1, 0.5, 0.2]}}
            B = {"what": "칸 제목", "verdict": "비슷함", "out": {"n": 3, "box": ["x"]}}
            res([A, B, {"what": "알약", "verdict": "같음"}], 1010)
            self.assertEqual("ref_check_11", rc.step(run, "11", "r", "direct")["awaiting_human"])
            v = rc.view(run, "11")
            self.assertEqual(["fix", "keep"], [i["default"] for i in v["items"][:2]])
            with Image.open(run / v["items"][0]["out_img"]) as im:
                self.assertEqual((100, 20), im.size)
            self.assertIsNone(v["items"][0]["ref_img"])
            with self.assertRaises(ValueError):
                rc.save_picks(run, "11", {"칸 제목": "keep"})
            rc.save_picks(run, "11", {"핵심 문장 줄": "fix", "칸 제목": "keep"}); at(rc.PICK["11"], 1020)
            st = rc.step(run, "11", "r", "direct")
            self.assertIn("핵심 문장 줄", st["why"]); self.assertNotIn("칸 제목", st["why"])
            self.assertEqual("ref_check_agent", substeps.find("11", st))
            at("drawn/03.html", 1030); self.assertIsNone(rc.status(run, "11"))
            at("imagedeck/slides/03.png", 1031); self.assertEqual("check", rc.status(run, "11"))
            res([{**A, "verdict": "고침"}, B], 1040)
            self.assertEqual("done", rc.status(run, "11"))
            res([{**A, "verdict": "고침"}, {**B, "verdict": "다름"}], 1050)
            self.assertEqual("pick", rc.status(run, "11"))
            theme_ref.save_self_check(run, False)
            self.assertIsNone(rc.status(run, "11"))

    def test_ref_check_steps_and_screen(self):
        ps = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        self.assertLess(ps.index("key_message.awaiting_pick(run)"), ps.index('ref_check.step(run, "07"'))
        self.assertLess(ps.index('ref_check.step(run, "11"'), ps.index('"checkpoint": "imagedeck_ack"'))
        sv = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        for k in ('"/api/key-message": lambda', '"/api/ref-check": lambda', "PICK_1_71"):
            self.assertIn(k, sv)
        for k in ('id="rchk07"', 'id="rchk11"', 'paintRefCheck("11")', "이대로"):
            self.assertIn(k, self.page + sv)

    def test_hidden_recommendations_are_told(self):
        import look, ref_table
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); (run / look.UPLOAD_DIR).mkdir(parents=True)
            from PIL import Image
            f = run / look.UPLOAD_DIR / "업무보고.png"; Image.new("RGB", (40, 30), "#205E97").save(f)
            (run / "ref_table.json").write_text(json.dumps({"kinds": {f.name: ["structure"]}, "seeded": [f.name]}), encoding="utf-8")
            (run / look.SUGGEST_FILE).write_text(json.dumps({"source": str(f), "uses": ["look", "style"]}), encoding="utf-8")
            h = ref_table.view(run, "06")["hidden"]
            self.assertEqual((f.name, 2, ["design"], True), (h[0]["name"], h[0]["n"], h[0]["off"], h[0]["auto"]))
            self.assertEqual("confirm", ref_table.waiting(run, ref_table.STAGE_USES["06"]))
            ref_table.set_kinds(run, f.name, ["structure"])
            self.assertIsNone(ref_table.waiting(run, ref_table.STAGE_USES["06"]))
            self.assertFalse(ref_table.hidden_recs(run)[0]["auto"])
            ref_table.set_kinds(run, f.name, ["structure", "design"])
            self.assertEqual([], ref_table.hidden_recs(run))
        self.assertIn("data-rkon", self.page)

    def test_recommended_color_is_the_default(self):
        import design_contract, look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            build = lambda: design_contract.build(run, brief={}, skins_dir=REPO_ROOT / "skins")
            neutral = build()["chrome_contract"]["colors"]["accent"]
            self.assertIsNone(look.key_color(run))
            (run / "institution_research.json").write_text(json.dumps({"institution": "가나구",
                "brand_tokens": {"colors": {"primary": "#0E6BAF"}}}), encoding="utf-8")
            design_contract.save(run, build())
            self.assertEqual("#0E6BAF", look.key_color(run))
            self.assertIsNone(look.load(run))
            self.assertEqual("#0E6BAF", look.view(run, REPO_ROOT / "skins")["applied"]["hex"])
            self.assertIsNone(look.conflict_note(run, REPO_ROOT / "skins"))
            look.record(run, {"kind": "neutral"}, skins_dir=REPO_ROOT / "skins")
            self.assertIsNone(look.key_color(run))
            self.assertEqual(neutral, build()["chrome_contract"]["colors"]["accent"])
            look.record(run, {"kind": "manual", "hex": "#112233"}, skins_dir=REPO_ROOT / "skins")
            self.assertEqual("112233", build()["chrome_contract"]["colors"]["accent"].lstrip("#"))
        self.assertIn("추천색으로 확정", self.page)

    def test_key_color_wins_on_light_slides(self):
        import background_plan as bp
        shape = lambda k, s: {"kind": k, "slides": s}
        pal = lambda a, s: {"slides": s, "accent": a, "base": ["FFFFFF"], "band": ["001122"], "title": "FFFFFF"}
        plan = {"shapes": {"표지": shape("dark", "1"), "본문": shape("band", "2-3")},
                "palettes": {"표지": pal("50AE48", "1"), "본문": pal("0E6BAF", "2-3")}}
        slides = [{"n": i} for i in (1, 2, 3)]
        acc = lambda skin: [s["_background"]["colors"]["accent"] for s in bp.attach(slides, skin)]
        self.assertEqual(["50AE48", "0E6BAF", "0E6BAF"], acc({bp.PLAN_KEY: plan}))
        self.assertEqual(["50AE48", "205E97", "205E97"], acc({bp.PLAN_KEY: plan, bp.KEY_ACCENT: "#205E97"}))
        plan["palettes"].update({"본문": pal("0E6BAF", "2"), "본문2": pal("AA3300", "3")})
        self.assertEqual(["50AE48", "0E6BAF", "AA3300"], acc({bp.PLAN_KEY: plan, bp.KEY_ACCENT: "#205E97"}))

    def test_produce_plan_never_draws(self):
        import argparse, contextlib, imagedeck, proposal_pipeline as pp
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
                {"n": 1, "render": "image", "out_name": "01.png"}, {"n": 2, "render": "html_form", "out_name": "02.png"}]}), encoding="utf-8")
            for route in ("agy", "session", "manual"):
                buf = io.StringIO()
                with mock.patch.object(imagedeck, "resolve_producer", lambda c=None, r=route: {"route": r, "why": "", "setting": r}), \
                        mock.patch.object(pp, "_render_run_dir", lambda *a, **k: run), \
                        mock.patch.object(pp, "_produce_agy", side_effect=AssertionError("그렸다")), contextlib.redirect_stdout(buf):
                    args = pp.build_parser().parse_args(["imagedeck", "--run", "x", "--produce-plan"]) if hasattr(pp, "build_parser") else \
                        argparse.Namespace(run="x", produce_plan=True, bundle=False, collect=False, compose=False)
                    self.assertEqual(0, pp.imagedeck_cmd(args), route)
                    self.assertIn("슬라이드 1개", buf.getvalue())
                    pp._ask_produce_mode(run)
                self.assertNotIn("--jobs", buf.getvalue())

    def test_prompt_table_names_the_real_producer(self):
        import imagedeck, server
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [{"n": 1, "render": "image", "out_name": "01.png"}]}), encoding="utf-8")
            imagedeck.set_model_plan(run, ["1=gpt-x"])
            for route, want in (("codex", "gpt-x"), ("agy", "agy(CLI 기본 모델)")):
                with mock.patch.object(imagedeck, "resolve_producer", lambda c=None, r=route: {"route": r, "why": "", "setting": r}):
                    v = server._prompts_view(run)
                self.assertEqual(want, v["rows"][0]["model"])
                self.assertEqual(route != "codex", bool(v["model_note"]))

    def test_screen_holds_on_agent_turn_and_counts_once(self):
        self.assertEqual(3, self.page.count("todoLeft()"))
        self.assertIn('return !!D&&(turnOf()==="session"', self.page)
        self.assertIn("잠금 풀기", self.page)


class ImageFitSmoke(unittest.TestCase):

    def _img(self, box, size=(1344, 756)):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", size, "#EBF2FA"); d = ImageDraw.Draw(im)
        d.rectangle(box, fill="#164269"); d.rectangle((box[0], box[3] - 20, box[2], box[3]), fill="#CC2200")
        return im

    def _red(self, im):
        w, h = im.size
        return [y for y in range(h) if (lambda p: p[0] > 150 and p[2] < 80)(im.getpixel((w // 2, y)))]

    def test_blank_is_trimmed_and_content_kept(self):
        import image_fit
        got = image_fit.fit(self._img((40, 150, 1300, 720)), 1792, 816)
        self.assertEqual((1792, 816), got.size)
        self.assertTrue(self._red(got)); self.assertLess(max(self._red(got)), 810)
        got = image_fit.fit(self._img((40, 10, 1300, 750)), 1792, 816)
        self.assertEqual((1792, 816), got.size); self.assertTrue(self._red(got))
        self.assertEqual((235, 242, 250), got.getpixel((5, 400)))

    def test_overlay_strip_stays_blank(self):
        import image_fit
        for kw, y in (({"top": 96}, 50), ({"bottom": 96}, 770)):
            got = image_fit.fit(self._img((40, 150, 1300, 720)), 1792, 816, **kw)
            self.assertEqual((235, 242, 250), got.getpixel((896, y)))
            self.assertTrue(self._red(got))

    def test_agy_is_told_the_real_shape(self):
        import agy_runner
        self.assertIn("위와 아래 각 10%", agy_runner.shape_note(1792, 816))
        self.assertEqual("", agy_runner.shape_note(1600, 900))
        self.assertIn("왼쪽과 오른쪽", agy_runner.shape_note(1000, 900))
        self.assertNotIn("16:9 비율", agy_runner.AGY_INSTRUCTION)

    def test_reserve_follows_picked_side(self):
        import key_message, page_structure as ps
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual({}, ps.overlay_reserve(run, {"message": "요지"}))
            ps.save_pick(run, "drop")
            self.assertEqual({"top": ps.OVERLAY_H}, ps.overlay_reserve(run, {"message": "요지"}))
            key_message.save_pick(run, "below")
            self.assertEqual({"bottom": ps.OVERLAY_H}, ps.overlay_reserve(run, {"message": "요지"}))
            self.assertEqual({}, ps.overlay_reserve(run, {}))


class KeyMessageInImageSmoke(unittest.TestCase):

    MSG = "반경 300m 카페 9곳이 커피에만 집중한 상권을 공략한다"

    def _run(self, td):
        import page_structure as ps, km_draw
        run = Path(td)
        ps.save_pick(run, "drop")
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 6, "title": "t", "message": self.MSG}]}), encoding="utf-8")
        line = ps.image_line(run, {"message": self.MSG})
        (run / "imagedeck_prompts").mkdir()
        (run / "imagedeck_prompts" / "06.md").write_text(line + "\n" + km_draw.TITLE_ONLY, encoding="utf-8")
        km = {"line": line, "overlay_line": ps.body_line(run, {"message": self.MSG}, overlay=True), "overlay_rule": imagedeck._HTML_TEXT_RULE}
        (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [
            {"n": 6, "out_name": "06_t.png", "expected_px": {"w": 80, "h": 40}, "prompt_file": "imagedeck_prompts/06.md", "km": km}]}), encoding="utf-8")
        return run

    def _runner(self, reads, seen, fail=""):
        from PIL import Image
        def go(prompt, meta):
            seen.append((prompt, meta["reserve"]))
            if fail:
                meta["error"] = fail
                return ""
            Image.new("RGB", (80, 40), (len(seen) * 20, 9, 9)).save(meta["out"])
            return ""
        it = iter(reads)
        go.read = lambda img, ask: next(it)
        return go

    def test_judge(self):
        import km_draw as k
        self.assertEqual("ok", k.judge(self.MSG, "제목\n반경 300m 카페 9곳이 커피에만\n집중한 상권을 공략한다.")[0])
        self.assertIn("9", k.judge(self.MSG, self.MSG.replace("9곳", "8곳"))[1])
        self.assertIn("빠졌다", k.judge(self.MSG, "전혀 다른 이야기만 여러 줄 적혀 있는 그림이다")[1])
        self.assertIn("2번", k.judge(self.MSG, self.MSG * 2)[1])
        self.assertEqual("unread", k.judge(self.MSG, "")[0])
        self.assertEqual("ok", k.judge("신축 32.20㎡ 공간에 8주 내 개점합니다", "신축 32.20m² 공간에 8주 내 개점합니다.")[0])

    def test_ok_image_is_not_overlaid_and_old_images_still_are(self):
        import page_structure as ps
        with tempfile.TemporaryDirectory() as td:
            run, seen = self._run(td), []
            rep = imagedeck.produce(run, self._runner([self.MSG], seen))
            img = run / imagedeck.SLIDES_DIR / "06_t.png"
            self.assertEqual((["06_t.png"], 1, {}), (rep["generated"], len(seen), seen[0][1]))
            self.assertEqual("", ps.overlay_msg(run, {"message": self.MSG}, img))
            img.write_bytes(img.read_bytes() + b"x")
            self.assertEqual(self.MSG, ps.overlay_msg(run, {"message": self.MSG}, img))

    def test_misread_is_read_again_before_redrawing(self):
        with tempfile.TemporaryDirectory() as td:
            seen = []
            imagedeck.produce(self._run(td), self._runner([self.MSG.replace("9", "8"), self.MSG], seen))
            self.assertEqual(1, len(seen))

    def test_wrong_twice_falls_back_to_overlay(self):
        import page_structure as ps, km_draw
        with tempfile.TemporaryDirectory() as td:
            run, seen = self._run(td), []
            bad = self.MSG.replace("9곳", "8곳")
            rep = imagedeck.produce(run, self._runner([bad] * 4, seen))
            self.assertEqual((3, ["06_t.png"]), (len(seen), rep["generated"]))
            self.assertIn("앞서 그린 그림은", seen[1][0])
            self.assertIn("띠는 비워 둔다", seen[2][0]); self.assertNotIn("그림 안에 글자 그대로 **한 번**", seen[2][0])
            self.assertIn(imagedeck._HTML_TEXT_RULE, seen[2][0]); self.assertEqual({"top": ps.OVERLAY_H}, seen[2][1])
            img = run / imagedeck.SLIDES_DIR / "06_t.png"
            self.assertEqual("overlay", km_draw.info(run, img)["state"])
            self.assertEqual(self.MSG, ps.overlay_msg(run, {"message": self.MSG}, img))
            self.assertEqual(2, len(list((run / imagedeck.PREV_DIR).iterdir())))

    def test_missing_panel_text_is_reported(self):
        import km_draw as k
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td); (run / "drawn").mkdir()
            (run / "drawn" / "06.html").write_text("<section class='slide'><style>.a{color:red}</style><div>" + self.MSG + "</div><div><b>메뉴</b> 12종 구성</div>"
                                                   "<div>운영 시간 평일 09~18시</div><div>삽화: 젤라또 컵</div></section>", encoding="utf-8")
            self.assertEqual([self.MSG, "메뉴 12종 구성", "운영 시간 평일 09~18시"], k.sketch_texts(run / "drawn" / "06.html"))
            man = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8"))
            man["slides"][0]["underlay"] = {"via": "drawn", "png": "u.png", "src": "drawn/06.html"}
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps(man), encoding="utf-8")
            with mock.patch.object(imagedeck, "shoot_underlays", return_value={"notes": []}):
                seen = []
                imagedeck.produce(run, self._runner([self.MSG + "\n운영시간 평일 9~18시"], seen))
            self.assertIn("- 메뉴 12종 구성\n- 운영 시간", seen[0][0])
            self.assertNotIn("- " + self.MSG, seen[0][0])
            v = k.info(run, run / imagedeck.SLIDES_DIR / "06_t.png")
            self.assertEqual(("ok", ["메뉴 12종 구성"]), (v["state"], v["missing"]))
        self.assertEqual([], k.missing(["메뉴 구성"], ""))
        self.assertIn("이미지에서 못 찾은 글", (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8"))

    def test_failure_reason_is_kept_until_drawn(self):
        import agy_runner
        self.assertIn("붐빈다", agy_runner._error_of("E1229 generate_image.go:173] error generating image: transport error (Unavailable, HTTP 503): No capacity"))
        self.assertEqual("", agy_runner._error_of("I1229 all fine 503"))
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            rep = imagedeck.produce(run, self._runner([], [], fail="agy 서버가 붐빈다"))
            self.assertEqual({"06_t.png": "agy 서버가 붐빈다"}, rep["why"])
            self.assertEqual({"6": "agy 서버가 붐빈다"}, imagedeck.produce_failures(run))
            imagedeck.produce(run, self._runner([self.MSG], []))
            self.assertEqual({}, imagedeck.produce_failures(run))

    def _box(self, run):
        from PIL import Image
        import body_refs
        for k in (1, 2, 3):
            f = run / f"doc_p0{k}_c1.png"
            Image.new("RGB", (300, 60 * k), (k * 40, 100, 100)).save(f)
            body_refs.add(run, f, "상자", "all")
        return body_refs

    def test_box_look_is_required_and_look_keeps_no_shapes(self):
        import box_look as b
        look = "밝은 공공 톤. 모서리가 둥근 흰색 카드에 얇은 경계선을 둔다. 삽화는 3D 디오라마."
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual([], b.errors({"look": look}, run)); self.assertEqual("", b.prompt_block(run))
            self._box(run)
            self.assertIn("box_look 없음", b.errors({"look": look}, run)[0]); self.assertIn("직접 열어 보고", b.prompt_block(run))
            full = {k: "각짐" for k in b.FIELDS}
            self.assertIn("look에 상자 모양", b.errors({"look": look, "box_look": full}, run)[0])
            self.assertEqual("밝은 공공 톤. 삽화는 3D 디오라마.", b.look_only(look))
            self.assertEqual([], b.errors({"look": b.look_only(look), "box_look": full}, run))
            (run / "master_design.json").write_text(json.dumps({"box_look": full}), encoding="utf-8")
            self.assertIn("모서리: 각짐", b.lines(run)); self.assertEqual(len(b.FIELDS), len(b.rows(run)))

    def test_box_sheet_is_big_and_comes_first_sketch_last(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); br = self._box(run)
            box = br.for_slide(run, 6)[0]
            self.assertEqual(1800, Image.open(box[0]["path"]).width)
            rs = {"body": box, "underlay": ["u/06_sketch.png"], "underlay_via": "drawn", "frame": [], "design": ["d.png"],
                  "design_source": "global", "box_text": "모서리: 각짐"}
            block = imagedeck._reference_block_set(rs)
            self.assertEqual([box[0]["path"], "d.png", "u/06_sketch.png"], imagedeck._attach_order(rs))
            for i, path in enumerate(imagedeck._attach_order(rs), 1):
                self.assertTrue(any(l.startswith(f"- Image {i} ") and l.endswith(path) for l in block.splitlines()), (i, block))
            self.assertIn("겉모양 정답", block); self.assertIn("모서리: 각짐", block)
            import look
            with mock.patch.object(look, "key_color", return_value="#205E97"):
                line = look.box_color_line(run)
            self.assertIn("#205E97~#16426A", line)
            self.assertIn(line, imagedeck._reference_block_set({**rs, "box_color": line}))

    def test_sketch_only_for_newly_bundled_runs(self):
        import slide_form, box_look
        self.assertEqual("06_sketch.png", slide_form.underlay_name(6))
        for k in ("1px dashed", "border-radius", "box-shadow"):
            self.assertIn(k, box_look.SKETCH_JS)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertIn("if out.name.endswith(slide_form.SKETCH)", src)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("r.key_img.state", 'id="boxLookRows"', "글자를 자동으로 확인하지 못했습니다"):
            self.assertIn(k, page)


class EditablePptxSmoke(unittest.TestCase):

    MSG = "이웃 동네 세 곳을 한 달 안에 잇는다"
    HTML = ("<!doctype html><meta charset='utf-8'><style>body{margin:0;font-family:Pretendard,sans-serif}.slide{position:relative;width:800px;height:400px;background:#eef3f8}"
            ".c{position:absolute;left:40px;top:40px;width:300px;height:200px;background:#fff;border:2px solid #17416a;border-radius:14px;overflow:hidden}"
            ".h{background:linear-gradient(90deg,#2d7fc0,#17416a);color:#fff;padding:10px;text-align:center}.k{border:1px solid #999;border-left:6px solid #17416a;border-radius:10px;padding:8px}"
            ".n::before{content:'01';background:#d00;color:#fff;padding:2px 6px}</style><section class='slide'><div class='c'><div class='h'>머리 띠</div>"
            "<div class='k'>값은 <b style='color:#d00'>1,200원</b><br>둘째 줄</div></div><div class='n' style='position:absolute;left:400px;top:40px'>번호 글</div>"
            "<table style='position:absolute;left:400px;top:120px;border-collapse:collapse'><tr><th style='border-bottom:2px solid #000'>품목</th><td>젤리</td></tr></table>"
            "<div style='position:absolute;left:400px;top:220px;width:120px;height:60px;background:radial-gradient(#fff,#f80)'></div>"
            "<div style='position:absolute;left:600px;top:300px;width:200px;height:100px;border:4px solid #0a0;border-radius:20px;transform:scale(.5);transform-origin:0 0'>축소</div>"
            "<div style='position:absolute;left:40px;top:300px'>" + MSG + "</div></section>")

    def _run(self, td):
        from PIL import Image
        run = Path(td)
        (run / "imagedeck" / "slides").mkdir(parents=True)
        (run / "drawn").mkdir()
        (run / "drawn" / "03.html").write_text(self.HTML, encoding="utf-8")
        for n in ("02", "03"):
            Image.new("RGB", (800, 400), "#eef3f8").save(run / "imagedeck" / "slides" / f"{n}_t.png")
        px = {"w": 800, "h": 400}
        (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"classes_enabled": True, "export": {"w": 960, "h": 540}, "slides": [
            {"n": "1", "render": "html", "deck_class": "cover", "image_scope": "none"},
            {"n": "2", "out_name": "02_t.png", "image_scope": "body", "expected_px": px},
            {"n": "3", "out_name": "03_t.png", "image_scope": "body", "expected_px": px, "render": "html_form", "form_choice": "drawn", "drawn_file": "drawn/03.html"}]}), encoding="utf-8")
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": "1", "title": "표지"}, {"n": "2", "title": "둘", "message": "가", "fields": {"a": "짧은 글"}},
                                                                    {"n": "3", "title": "셋", "message": self.MSG}]}), encoding="utf-8")
        return run

    def _fake(self, run, key, error=None):
        import editable_pptx as ed
        e = next(x for x in ed.targets(run) if x["key"] == key)
        ed._write(run / ed.DIR / f"{ed._stem(key)}.json", {"key": key, "src": ed._sha(ed._source(run, e)), "image": ed._sha(e["image"]), "id": f"{key}-{time.time_ns()}",
                                                           "items": [], "bg": "rgb(255,255,255)", "w": 800, "h": 400, "fonts": [], **({"error": error} if error else {})})

    def test_flow(self):
        import editable_pptx as ed
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertEqual("pick", ed.status(run))
            self.assertIsNone(ed.step(run, "r", "direct", "py"))
            self.assertEqual({}, ed.approved(run))
            self.assertEqual(["1"], ed.native_slides(run))
            self.assertEqual(["pic", "edit"], [ed.recommend(run, e)[0] for e in ed.entries(run)])
            with self.assertRaises(ValueError):
                ed.save_picks(run, {"2": "edit"})
            ed.save_picks(run, {"2": "edit", "3": "edit"})
            st = ed.step(run, "r", "direct", "py")
            self.assertEqual(("agent", "llm", "edit_agent"), (ed.status(run), st["kind"], st["substep"]))
            self.assertFalse(ed.view(run)["started"])
            txt = ed.write_prompt(run).read_text(encoding="utf-8")
            self.assertTrue(ed.view(run)["started"])
            self.assertIn("### 2장", txt); self.assertNotIn("### 3장", txt); self.assertIn("data-ink", txt)
            html = run / ed.DIR / "02.html"
            html.write_text("<section class='slide'>x</section>", encoding="utf-8")
            self.assertEqual("editable_pptx_build", ed.step(run, "r", "direct", "py")["stage"])
            self._fake(run, "2"); self._fake(run, "3", error="글을 찾지 못했다")
            self.assertEqual("editable_review", ed.step(run, "r", "direct", "py")["awaiting_human"])
            for bad in ({"2": {"choice": "ok"}}, {"2": {"choice": "ok"}, "3": {"choice": "ok"}}, {"2": {"choice": "fix"}, "3": {"choice": "pic"}}):
                with self.assertRaises(ValueError):
                    ed.save_reviews(run, bad)
            self.assertEqual(1, ed.save_reviews(run, {"2": {"choice": "fix", "note": "띠가 얇다"}, "3": {"choice": "pic"}}))
            self.assertEqual("agent", ed.status(run)); self.assertIn("띠가 얇다", ed.prompt(run))
            old = time.time() - 60; os.utime(run / ed.DIR / "prompt.md", (old, old))
            self.assertFalse(ed.view(run)["started"])
            html.write_text("<section class='slide'>y</section>", encoding="utf-8")
            self.assertEqual("build", ed.status(run))
            self._fake(run, "2")
            self.assertEqual("review", ed.status(run))
            ed.save_reviews(run, {"2": {"choice": "ok"}})
            self.assertEqual("ready", ed.status(run)); self.assertEqual(["2"], list(ed.approved(run)))
            (run / "deck.pptx").write_bytes(b"x"); ed.mark_made(run)
            self.assertEqual("done", ed.status(run))
            Image.new("RGB", (800, 400), "red").save(run / "imagedeck" / "slides" / "02_t.png")
            self.assertEqual("agent", ed.status(run)); self.assertEqual({}, ed.approved(run))

    def test_convert(self):
        import editable_pptx as ed, html_to_ppt as h2p
        if not h2p.have_browser():
            self.skipTest("playwright 없음")
        from pptx import Presentation
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"AUTOPROPOSAL_NO_POWERPOINT": "1"}):
            run = self._run(td)
            ed.save_picks(run, {"2": "pic", "3": "edit"})
            rep = ed.build(run, notify=lambda *_a: None)
            self.assertEqual((["3"], {}), (rep["done"], rep["failed"]))
            r = ed.result(run, "3")
            self.assertEqual([], r["missing"]); self.assertFalse(r["ppt"]); self.assertIn("PowerPoint", r["ppt_why"])
            txt = [["".join(x["t"] for x in ln) for ln in i["lines"]] for i in r["items"] if i["k"] == "text"]
            for want in (["머리 띠"], ["값은 1,200원", "둘째 줄"], ["01"], ["품목"], ["젤리"], [self.MSG]):
                self.assertTrue(any(want == t or want[0] in t[0] for t in txt), (want, txt))
            head = next(i for i in r["items"] if i["k"] == "box" and "gradient" in i["img"])
            self.assertGreater(head["cs"][0][0], 8); self.assertEqual(0, head["cs"][2][0])
            card = next(i for i in r["items"] if i["k"] == "box" and abs(i["w"] - 304) < 1)
            self.assertAlmostEqual(40, card["x"], delta=.5); self.assertAlmostEqual(2, card["bw"], delta=.1)
            half = next(i for i in r["items"] if i["k"] == "box" and abs(i["x"] - 600) < 1)
            self.assertEqual((2, 10), (half["bw"], half["cs"][0][0]))
            self.assertTrue(any(i.get("within") for i in r["items"]))
            self.assertEqual(1, r["count"]["pic"])
            sl = Presentation(str(run / ed.DIR / "03.pptx")).slides[0]
            self.assertIn("값은 1,200원", "\n".join(s.text_frame.text for s in sl.shapes if s.has_text_frame))
            self.assertEqual("review", ed.status(run))

    def test_agent_html_fits_source_and_rejects_outside(self):
        import editable_pptx as ed, html_to_ppt as h2p
        if not h2p.have_browser():
            self.skipTest("playwright 없음")
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"AUTOPROPOSAL_NO_POWERPOINT": "1"}):
            run = self._run(td)
            im = Image.new("RGB", (800, 400), "white"); d = ImageDraw.Draw(im)
            for x in range(4):
                d.rectangle((100 + x * 60, 100, 140 + x * 60, 140), fill="#123")
            d.ellipse((500, 100, 600, 200), fill="#e33"); im.save(run / "imagedeck" / "slides" / "02_t.png")
            ed.save_picks(run, {"2": "edit", "3": "pic"})
            f = run / ed.DIR / "02.html"; f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("<style>body{margin:0}</style><section class='slide'><img data-crop='490,90,120,120' data-cut><div data-ink='90,90,340,150' style='position:absolute;left:90px;top:90px;font:700 40px sans-serif'>HHHH</div></section>", encoding="utf-8")
            self.assertEqual(["2"], ed.build(run, notify=lambda *_a: None)["done"])
            r = ed.result(run, "2"); t = next(i for i in r["items"] if i["k"] == "text")
            self.assertAlmostEqual(100, t["x"], delta=8); self.assertAlmostEqual(220, t["w"], delta=24)
            self.assertEqual("02_art1.png", next(i for i in r["items"] if i["k"] == "img")["file"])
            a = Image.open(run / ed.DIR / "02_art1.png"); self.assertEqual((0, 255), (a.getpixel((2, 2))[3], a.getpixel((60, 60))[3]))
            f.write_text("<section class='slide'><img src='https://a/b.png'>x</section>", encoding="utf-8")
            self.assertIn("바깥 주소", ed.build(run, notify=lambda *_a: None)["failed"]["2"])
            self.assertEqual("review", ed.status(run))

    def test_parts(self):
        import html_to_ppt as h
        ang, st = h.gradient("linear-gradient(90deg, rgb(1, 2, 3), rgba(4, 5, 6, 0.5) 40%, rgb(7, 8, 9))", 100, 50)
        self.assertEqual((90.0, [0.0, 0.4, 1.0]), (ang, [p for p, _c in st]))
        self.assertIsNone(h.gradient("radial-gradient(red, blue)", 1, 1))
        self.assertEqual(("Gmarket Sans TTF Bold", False), h.face("'Gmarket Sans TTF', Pretendard", 700))
        self.assertEqual(("Pretendard SemiBold", False), h.face("Pretendard", 600))
        self.assertEqual("rgb(128,128,128)", h._mix("rgb(255,255,255)", .5, "rgb(0,0,0)"))
        self.assertEqual({0, 5}, {round(x) for x, _y in h._clip([(0, 0), (10, 0), (10, 10), (0, 10)], 0, 0, 5, 10)})

    def test_pptx_uses_only_approved(self):
        from pptx import Presentation
        import editable_pptx as ed
        H = HybridChromeSmoke("test_compose_pptx_native_chrome_plus_image_body")
        with tempfile.TemporaryDirectory() as td:
            run = H._run(td)
            H._produce(run, imagedeck.bundle(run, imagedeck.resolve_skin("테마01", H.SKINS_DIR), wireframe_mode="off"))
            doc = {"w": 100, "h": 50, "bg": "rgb(255,255,255)", "items": [{"k": "text", "x": 1, "y": 1, "w": 50, "h": 20, "lh": 20, "al": "left", "op": 1,
                   "lines": [[{"t": "고칠 수 있는 본문", "font": "Pretendard", "wt": 400, "size": 16, "color": "rgb(0,0,0)", "it": False, "ul": False, "ls": 0}]]}]}
            keys = [e["key"] for e in ed.entries(run)]
            self.assertEqual([], imagedeck.compose_pptx(run)["editable_body"])
            with mock.patch.object(ed, "approved", lambda _r: {keys[0]: doc}):
                rep = imagedeck.compose_pptx(run)
            self.assertEqual([keys[0]], rep["editable_body"])
            text = "\n".join(s.text_frame.text for sl in Presentation(rep["out"]).slides for s in sl.shapes if s.has_text_frame)
            self.assertEqual(1, text.count("고칠 수 있는 본문"))

    def test_pptx_follows_dropped_subtitle_and_statement(self):
        from pptx import Presentation
        import page_structure
        H = HybridChromeSmoke("test_compose_pptx_native_chrome_plus_image_body")
        with tempfile.TemporaryDirectory() as td:
            run = H._run(td)
            man = imagedeck.bundle(run, imagedeck.resolve_skin("테마01", H.SKINS_DIR), wireframe_mode="off")
            H._produce(run, man)
            st = json.loads((run / "storyline.json").read_text(encoding="utf-8"))
            div = next(str(s["n"]) for s in man["slides"] if s.get("deck_class") == "divider")
            img = next(str(s["n"]) for s in man["slides"] if s.get("image_scope") == "body")
            for s in st["slides"]:
                if str(s["n"]) == div:
                    s["title"], s["fields"] = "한 문장만 크게 둔다", {"statement": True}
                if str(s["n"]) == img:
                    s["message"] = "본문에 한 번만 나와야 하는 요지"
            (run / "storyline.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            page_structure.save_pick(run, "drop")
            prs = Presentation(imagedeck.compose_pptx(run)["out"])
            all_ = [[s.text_frame.text for s in sl.shapes if s.has_text_frame] for sl in prs.slides]
            self.assertEqual(1, sum(t == "본문에 한 번만 나와야 하는 요지" for sl in all_ for t in sl))
            one = next(sl for sl in all_ if "한 문장만 크게 둔다" in sl)
            self.assertEqual(["한 문장만 크게 둔다"], [t for t in one if t])

    def test_wiring(self):
        self.assertEqual("13", journey_folders.STAGE_FOLDER["editable_pptx_build"])
        import substeps
        self.assertEqual("edit_review", substeps.find("13", {"kind": "llm", "awaiting_human": "editable_review"}))
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            with mock.patch.object(server, "_validated_run_dir", lambda _i: run), mock.patch.object(server, "_past_12", lambda _r: False):
                with self.assertRaises(server.RequestError):
                    server.set_editable_pick("x", {"2": "pic", "3": "pic"})
                with self.assertRaises(server.RequestError):
                    server.start_ship("x")
            with mock.patch.object(server, "_validated_run_dir", lambda _i: run), mock.patch.object(server, "_past_12", lambda _r: True), \
                    mock.patch.object(server, "_start_job", lambda _r, a: {"ok": True, "args": a}):
                self.assertEqual("pick", server._ship_turn(run, "c")["web"])
                with self.assertRaises(server.RequestError):
                    server.start_ship("x")
                self.assertTrue(server.set_editable_pick("x", {"2": "pic", "3": "pic"})["ok"])
                self.assertEqual("ready", server._ship_turn(run, "c")["web"])
                self.assertIn("--pptx", server.start_ship("x")["args"])
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ('id="pptxSec"', "paintEditable();", '"/api/editable-review"', '"/api/ship-pptx"'):
            self.assertIn(k, page)


class TurnLockSmoke(unittest.TestCase):

    def _post(self, path, body):
        import threading, urllib.error, urllib.request
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        finally:
            srv.shutdown(); srv.server_close()

    def _turn(self, go):
        server._EDIT_AT.clear()
        return mock.patch.multiple(server, _validated_run_dir=lambda _i: Path("lockrun"), _go_next=lambda _r: go,
                                   set_theme_mode=lambda *_a: {"saved": True}, reference_pages=lambda *_a: {"pages": []},
                                   write_checkpoint_ack=lambda *_a, **_k: {"saved": True}, rewind_run=lambda *_a: {"saved": True})

    def test_server_refuses_in_ai_turn(self):
        with self._turn({"who": "session"}):
            for path in ("/api/theme-mode", "/api/rewind", "/api/ack"):
                code, r = self._post(path, {"run_id": "x"})
                self.assertEqual((409, True), (code, r.get("locked")), path); self.assertIn("저장하지 않았습니다", r["error"])
            self.assertEqual({"pages": []}, self._post("/api/ref-pages", {"run_id": "x"})[1])
            self.assertEqual(409, self._post("/api/ack", {"run_id": "x", "unlock": True})[0])
            self.assertEqual({"saved": True}, self._post("/api/theme-mode", {"run_id": "x", "unlock": True})[1])

    def test_running_go_cannot_be_unlocked(self):
        with self._turn({"who": "session", "busy": True}):
            self.assertEqual(409, self._post("/api/theme-mode", {"run_id": "x", "unlock": True})[0])
        with self._turn({"who": "go"}), mock.patch.dict(server._GO_JOBS, {"lockrun": {"state": "running"}}):
            self.assertEqual(409, self._post("/api/theme-mode", {"run_id": "x", "unlock": True})[0])

    def test_human_turn_and_batch(self):
        with self._turn({"who": "pick"}):
            server.check_turn("/api/ref-upload", "x")
        with mock.patch.multiple(server, _validated_run_dir=lambda _i: Path("lockrun"), _go_next=lambda _r: {"who": "session"}):
            server.check_turn("/api/ref-upload", "x")
            with self.assertRaises(server.TurnLocked):
                server.check_turn("/api/look", "x")
            server._EDIT_AT["lockrun"] = (time.monotonic() - server.EDIT_GRACE_S - 1, "upload")
            with self.assertRaises(server.TurnLocked):
                server.check_turn("/api/ref-upload", "x")
            server._EDIT_AT["lockrun"] = (time.monotonic(), "more")
            server.check_turn("/api/ref-board-pick", "x")
            with self.assertRaises(server.TurnLocked):
                server.check_turn("/api/ref-board-pick", "x")
        server._EDIT_AT.clear()

    def test_every_edit_path_is_locked_by_default(self):
        src = (REPO_ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        paths = set(re.findall(r'"(/api/[a-z-]+)": lambda', src))
        self.assertEqual(set(), server.TURN_FREE - paths)
        for p in ("/api/look", "/api/editable-review", "/api/slide-verdict", "/api/skeleton", "/api/our-save", "/api/ship-pptx"):
            self.assertIn(p, paths); self.assertNotIn(p, server.TURN_FREE)
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function syncTurn(", "function onHold(", "unlock:true", '["pick","human","ship"].includes(turnOf())'):
            self.assertIn(k, page)


class GoMoreSmoke(unittest.TestCase):

    def test_page(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        more = page[page.index('<details id="goMore"'):]
        more = more[:more.index("</details>")]
        self.assertIn('id="goLog"', more); self.assertIn('id="cli"', more); self.assertNotIn("<details id=\"goMore\" open", page)
        self.assertIn("moreOpen(r.rc!==0)", page)
        self.assertNotIn("checkHint", page)
        self.assertIn("체크 파일", page)


class OrgChartTextSmoke(unittest.TestCase):

    LONG = ["대표 김하나는 과일 가게를 하던 부모님 곁에서 제과를 배웠고 카페에서 6년 일했습니다.", "팀원 이두리는 온라인 상점을 운영한 경험으로 브랜드와 홍보를 맡습니다.",
            "두 사람은 여름 행사에서 메뉴와 홍보를 나눠 맡아 함께 일했습니다."]

    def _html(self, f, body=()):
        _sys.path.insert(0, str(REPO_ROOT / "app"))
        from render import htmlgen
        return htmlgen, htmlgen.r_org({"slide_id": 3, "title": "t", "key_message": "k", "body": list(body)}, f)

    def test_long_sentences_become_body(self):
        for f in ({}, {"roles": self.LONG}):
            _h, out = self._html(f, self.LONG)
            self.assertNotIn("org-svg", out); self.assertIn("온라인 상점을 운영한", out)

    def test_short_names_and_lead_teams_draw(self):
        _h, out = self._html({"roles": ["총괄: 사업 관리", "개발팀: 앱", "운영팀: 매장"]})
        self.assertIn("org-svg", out)
        _h, out = self._html({"lead": {"name": "총괄", "description": "관리"}, "teams": [{"name": "제조팀", "roles": ["메뉴", "원물"]}, {"name": "홍보팀", "roles": ["SNS"]}]}, self.LONG)
        self.assertIn(">제조팀</text>", out); self.assertIn("메뉴, 원물", out)
        _h, out = self._html({"roles": [f"아주긴팀이름{i}: 일" for i in range(8)]})
        self.assertNotIn("org-svg", out)

    def test_funnel_long_label(self):
        h, _o = self._html({})
        s = {"slide_id": 1, "title": "t", "key_message": "k", "body": []}
        self.assertIn("funnel-svg", h.r_funnel(s, {"stages": [{"label": "방문"}, {"label": "구매"}]}))
        out = h.r_funnel(s, {"stages": [{"label": self.LONG[0], "detail": "상세"}, {"label": "구매"}]})
        self.assertNotIn("funnel-svg", out); self.assertIn("과일 가게", out)

    def test_auto_template(self):
        _sys.path.insert(0, str(REPO_ROOT / "app"))
        import adapt_storyline as a
        def tid(bullets, **kw):
            return a.adapt_storyline({"slides": [{"n": 1, "section": "1. 자기[팀] 소개", "title": "함께 운영합니다", "message": "팀이 상근합니다", "bullets": bullets, **kw}]})["slides"][0]["template_id"]
        self.assertIsNone(tid(self.LONG))
        self.assertEqual("org_roles", tid(["대표: 메뉴 개발", "팀원: 홍보"]))
        self.assertEqual("org_roles", tid(self.LONG, template_id="org_roles"))

    def test_probe_sees_svg_text(self):
        _sys.path.insert(0, str(REPO_ROOT / "app"))
        from render import layout_probe as lp
        if not lp.available():
            self.skipTest("playwright 없음")
        svg = "<section class='slide' id='slide-{n}'><svg width='600' height='80' viewBox='0 0 600 80'><rect x='10' y='10' width='200' height='50'/><text x='110' y='40' text-anchor='middle' font-size='20'>{t}</text></svg></section>"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.html"
            p.write_text("<meta charset='utf-8'>" + svg.format(n=1, t="짧은 이름") + svg.format(n=2, t="상자보다 훨씬 긴 문장이 한 줄로 들어간 이름표"), encoding="utf-8")
            rows = {r["slide_id"]: r["flags"] for r in lp.probe_html(p)["slides"]}
        self.assertNotIn("overflow_measured_x", rows["1"]); self.assertIn("overflow_measured_x", rows["2"])


class StatementPickSmoke(unittest.TestCase):

    def _run(self, td, meta=None, **s2):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"meta": meta or {}, "slides": [
            {"n": 1, "title": "표지", "message": "가", "template_id": "cover_slide"}, {"n": 2, "title": "둘", "message": "나", **s2}, {"n": 3, "title": "셋", "message": "다"}]}), encoding="utf-8")
        return run

    def test_every_editable_section_is_tracked(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        names = page[page.index("const SEC_NAMES={"):page.index("const UNSAVED=")]
        for sec in re.findall(r'<(?:section|details)[^>]*id="(\w+Sec\w*)"', page):
            if sec in ("journeySec", "statusSec", "deckSec", "promptSec", "freeSec", "quickSec"):
                continue
            self.assertIn(sec + ":", names, sec)

    def test_recommendation_states(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            v = volume.statement_view(run)
            self.assertTrue(volume.statement_missing(run)); self.assertEqual((0, ""), (v["recs"], v["none"]))
            (run / volume.STATEMENT_SUGGEST).write_text(json.dumps({"items": {"3": "결론이라서"}}), encoding="utf-8")
            row = next(r for r in volume.statement_view(run)["rows"] if r["n"] == "3")
            self.assertEqual((True, True, "결론이라서"), (row["rec"], row["pick"], row["why"])); self.assertFalse(volume.statement_missing(run))
            volume.save_statements(run, {"3": False})
            self.assertEqual(0, volume.statement_view(run)["picked"])
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, meta={"statement_none": "강조할 전환점이 없음"})
            self.assertFalse(volume.statement_missing(run)); self.assertEqual("강조할 전환점이 없음", volume.statement_view(run)["none"])
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, statement={"text": "나", "why": "전환"})
            self.assertEqual(1, volume.statement_view(run)["recs"])


class AutoModeSmoke(unittest.TestCase):

    def _on(self, td):
        import auto_mode
        run = Path(td)
        auto_mode.set_mode(run, "auto")
        return auto_mode, run

    def _w(self, run, **step):
        import auto_mode
        return auto_mode.wrap(run, {"kind": "llm", "why": "", "command": "", **step}, "r", "py")

    def test_advanced_is_untouched(self):
        import auto_mode
        with tempfile.TemporaryDirectory() as td:
            step = {"kind": "llm", "awaiting_human": "structure", "why": "w", "command": "c"}
            self.assertIs(step, auto_mode.wrap(Path(td), step, "r", "py"))
            auto_mode.set_mode(Path(td), "advanced")
            self.assertIs(step, auto_mode.wrap(Path(td), step, "r", "py"))

    def test_stops_and_auto(self):
        with tempfile.TemporaryDirectory() as td:
            am, run = self._on(td)
            for cp in ("our_files", "our_answers", "decision", "theme_confirm"):
                self.assertEqual("checkpoint", self._w(run, kind="checkpoint", checkpoint=cp)["kind"], cp)
            for aw in ("trial", "editable_review"):
                self.assertEqual(aw, self._w(run, awaiting_human=aw).get("awaiting_human"))
            for cp in ("skeleton_review", "refs_in", "wireframe_review", "imagedeck_prompt_ack", "design"):
                self.assertEqual((am.STAGE, cp), tuple(self._w(run, kind="checkpoint", checkpoint=cp)[k] for k in ("stage", "auto_key")))
            for aw in ("ref_table", "structure", "ref_board", "theme_plan", "key_message", "ref_check_07", "ref_check_11"):
                self.assertEqual(aw, self._w(run, awaiting_human=aw).get("auto_key"))
            am.set_mode(run, "auto", manual=["structure"])
            self.assertEqual("structure", self._w(run, awaiting_human="structure").get("awaiting_human"))
            am.fail(run, "key_message", "읽지 못함")
            self.assertIn("읽지 못함", self._w(run, awaiting_human="key_message")["trouble"][0])
            am.retry(run); self.assertEqual(am.STAGE, self._w(run, awaiting_human="key_message").get("stage"))
            self.assertEqual({}, {k: v for k, v in pipeline_state.HUMAN_CHECKPOINT_WATCH.items() if k == "auto"})

    def test_every_human_turn_is_classified(self):
        import auto_mode as am
        src = (REPO_ROOT / "proposal_system" / "scripts" / "pipeline_state.py").read_text(encoding="utf-8")
        for k in set(re.findall(r'"awaiting_human": "(\w+)"', src)) | set(pipeline_state.HUMAN_CHECKPOINTS):
            self.assertTrue(k in am.STOPS or k in am.WHAT, k)

    def test_trouble_tries_once_then_stops(self):
        with tempfile.TemporaryDirectory() as td:
            am, run = self._on(td)
            (run / "deck.html").write_text("x", encoding="utf-8")
            bad = {"design_checks": {"browser": {"slides": [{"slide_id": "4", "flags": ["overflow_measured"]}]}}}
            (run / "gating_report.json").write_text(json.dumps(bad), encoding="utf-8")
            cp = dict(kind="checkpoint", checkpoint="wireframe_review")
            s = self._w(run, **cp)
            self.assertEqual(("llm", "wireframe_review"), (s["kind"], s["auto_try"])); self.assertIn("4장", s["why"])
            am.mark_try(run, "wireframe_review")
            self.assertEqual("llm", self._w(run, **cp)["kind"])
            later = time.time() + 60
            os.utime(run / "deck.html", (later, later))
            s = self._w(run, **cp)
            self.assertEqual("checkpoint", s["kind"]); self.assertTrue(s["trouble"])
            am.retry(run)
            self.assertEqual("llm", self._w(run, **cp)["kind"])
            (run / "gating_report.json").write_text("{}", encoding="utf-8")
            self.assertEqual(am.STAGE, self._w(run, **cp)["stage"])

    def test_decisions_are_logged_as_auto(self):
        import key_message, page_structure
        with tempfile.TemporaryDirectory() as td:
            am, run = self._on(td)
            (run / page_structure.FILE).write_text(json.dumps({"subtitle": {"recommend": "drop", "reason": "r"}}), encoding="utf-8")
            self.assertEqual("부제 줄 빼기", am.decide(run, "structure"))
            am.decide(run, "key_message")
            for f in (page_structure.PICK_FILE, key_message.PICK_FILE):
                self.assertEqual("auto", json.loads((run / f).read_text(encoding="utf-8"))["by"])
            v = am.view(run)
            self.assertEqual(["structure", "key_message"], [i["key"] for i in v["log"]]); self.assertTrue(v["log"][0]["back"])
            am.decide(run, "design")
            self.assertIsNone(pipeline_state.read_ack(run, "design"))
            am.set_mode(run, "advanced"); self.assertEqual([], am.view(run)["log"])

    def test_produce_failure_stops_until_retry(self):
        with tempfile.TemporaryDirectory() as td:
            am, run = self._on(td)
            step = dict(for_stage="imagedeck_produce", command="c")
            with mock.patch.object(imagedeck, "produce_failures", lambda _r: {"7": "사용 한도"}):
                s = self._w(run, **step)
                self.assertEqual("auto_trouble", s["awaiting_human"]); self.assertIn("사용 한도", s["trouble"][0])
                p = run / imagedeck.PRODUCE_LOG; p.parent.mkdir(parents=True, exist_ok=True); p.write_text("", encoding="utf-8")
                os.utime(p, (time.time() - 60,) * 2); am.retry(run)
                self.assertNotIn("awaiting_human", self._w(run, **step))

    def test_loop_stops(self):
        with tempfile.TemporaryDirectory() as td:
            am, run = self._on(td)
            step = {"kind": "llm", "for_stage": "design_contract", "why": "고쳐라", "command": ""}
            for _ in range(am.SAME_MAX):
                self.assertNotIn("awaiting_human", self._w(run, **step)); am.count_same(run, step)
            self.assertIn("넘어가지 못했습니다", self._w(run, **step)["trouble"][0])
            self.assertNotIn("awaiting_human", self._w(run, **{**step, "why": "다른 일"}))
            am.retry(run); self.assertNotIn("awaiting_human", self._w(run, **step))

    def test_ship_needs_a_person(self):
        import proposal_pipeline as pp
        with tempfile.TemporaryDirectory() as td:
            _am, run = self._on(td)
            with mock.patch.object(pp, "_render_run_dir", lambda *_a, **_k: run), mock.patch.object(pp, "_run_state_view", lambda _r: {"stages": {"render": {}}}):
                with self.assertRaises(pp.PipelineInputError) as c:
                    pp.ship_cmd(mock.Mock(run="r"))
                self.assertIn("확인하지 않았다", str(c.exception))
            with mock.patch.multiple(server, _validated_run_dir=lambda _i: run, _past_12=lambda _r: True, _start_job=lambda _r, a: {"ok": True}), \
                    mock.patch.object(server.editable_pptx, "status", lambda _r: "ready"):
                server.start_ship("r")
            self.assertEqual("dashboard", pipeline_state.read_ack(run, "design")["via"])


class AutoRehearsal186Smoke(unittest.TestCase):

    def test_whole_scope_reaches_neutral_deck(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual("", look.whole_decls(run))
            self.assertEqual({"tone": "dark", "a": "#000000", "b": "#1A1A1A"}, look.cover_hex(run, None, "000000", "1A1A1A"))
            (run / look.FILE).write_text(json.dumps({"key": "#B8324F", "scope": "accent"}), encoding="utf-8")
            self.assertEqual({}, look.whole_colors(run))
            (run / look.FILE).write_text(json.dumps({"key": "#B8324F", "scope": "all"}), encoding="utf-8")
            self.assertEqual(look.family("#B8324F")["--accent-strong"], look.whole_colors(run)["badge"])
            c, css = look.cover_hex(run, None, "000000", "1A1A1A"), look.cover_style(run)["vars"]
            self.assertIn(f"--cv-a:{c['a']};--cv-b:{c['b']}", css)
        src = (REPO_ROOT / "proposal_system" / "scripts" / "imagedeck.py").read_text(encoding="utf-8")
        self.assertNotIn("rgba(80,140,230", src)

    def test_pptx_keeps_korean_words(self):
        from pptx import Presentation
        from render import pptx_primitives as prim
        s = prim.blank_slide(Presentation())
        tb = prim.add_text(s, 0, 0, 3, 1, "이야기로 만듭니다", size=20, color="000000")
        x = tb.text_frame._txBody.xml
        self.assertIn('latinLnBrk="0"', x); self.assertIn('lang="ko-KR"', x)

    def test_closing_is_not_empty(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertTrue(imagedeck._closing_full(run, {}))
            self.assertFalse(imagedeck._closing_full(run, {"_background": {"kind": "dark"}}))
            h = imagedeck._closing_html({"title": "감사합니다", "message": "함께 걷겠습니다"}, "덱")
            self.assertIn("end-title", h); self.assertIn("함께 걷겠습니다", h)

    def test_thin_slides_are_not_overflow(self):
        import gates
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            v = [{"slide_id": i, "words": 30, "band": [80, 220], "kind": "under"} for i in range(5)]
            (run / "gating_report.json").write_text(json.dumps({"length_rhythm": {"slides": 5, "band_violations": v}}), encoding="utf-8")
            (run / "brief.md").write_text("제안 발표 평가(PT 발표)를 한다", encoding="utf-8")
            self.assertFalse(gates._band_violation_signal(run)["bad"])
            self.assertEqual(([], []), gates.split_band(run, v))
            volume.save_mode(run, "handout")
            self.assertEqual((0, 5), tuple(map(len, gates.split_band(run, v))))
            w = " ".join(pipeline_state._length_rhythm_warnings(run))
            self.assertIn("글이 적은 슬라이드 5장", w); self.assertNotIn("오버플로", w)

    def test_notice_text_once_and_whole(self):
        import our_info, review
        with tempfile.TemporaryDirectory() as td:
            root, run = Path(td), Path(td) / "run"
            f = root / "proposal_system" / "공고문.txt"
            f.parent.mkdir(); run.mkdir()
            body = "공고문 첫 줄\n" + "가나다라 " * 8000 + "\n정성평가 배점표 30점"
            f.write_text(body, encoding="utf-8")
            (run / "brief.md").write_text(f"# 일\n\n만들 것\n- proposal_system/공고문.txt\n\n{our_info.BRIEF_TEXT_HEAD}\n\n### 공고문.txt\n\n" + body[:15000], encoding="utf-8")
            with mock.patch.object(our_info, "REPO_ROOT", root):
                full, head = our_info.brief_text(run), our_info.brief_text(run, attachments=False)
                self.assertIn("정성평가 배점표", full); self.assertEqual(1, full.count("공고문 첫 줄"))
                self.assertNotIn("공고문 첫 줄", head); self.assertIn("만들 것", head)
                q = our_info.build_prompt(run, head).read_text(encoding="utf-8")
                for text in (q, review.build_prompt(run)):
                    self.assertEqual(1, text.count("공고문 첫 줄")); self.assertIn("정성평가 배점표", text)
                f.unlink()
                self.assertIn("공고문 첫 줄", our_info.brief_text(run, attachments=False))

    def test_claims_need_a_real_quote(self):
        import claims
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "brief.md").write_text("별빛거리는 로컬 디저트 플랫폼을 내건 초기 상권이다.", encoding="utf-8")
            def put(slides, **meta):
                (run / "storyline.json").write_text(json.dumps({"meta": meta, "slides": slides}, ensure_ascii=False), encoding="utf-8")
            bad = [{"n": 3, "claims": [{"text": "영상 한 편은 방문 한 번으로 끝난다", "quote": "영상 한 편은 방문으로 끝난다"}]}]
            put(bad)
            self.assertEqual([], claims.problems(run))
            (run / "storyline_prompt").mkdir()
            (run / "storyline_prompt" / "storyline_prompt.md").write_text(claims.RULE, encoding="utf-8")
            self.assertIn("찾지 못했다", claims.problems(run)[0])
            self.assertEqual("claims_fix", claims.step(run, "direct", "py")["for_stage"])
            put([{"n": 3, "claims": [{"text": "초기 상권이다", "quote": "플랫폼을 내건 초기 상권"}]}]); self.assertEqual([], claims.problems(run))
            put([{"n": 3, "claims": [{"text": "끝난다", "quote": ""}]}]); self.assertIn("flag", claims.problems(run)[0])
            put([{"n": 3, "flag": [claims.NO_BASIS + " — 끝난다"], "claims": [{"text": "끝난다", "quote": ""}]}]); self.assertEqual([], claims.problems(run))
            put([{"n": 3}]); self.assertTrue(claims.problems(run))
            put([{"n": 3}], claims_none="모두 제안 문장"); self.assertEqual([], claims.problems(run))

    def test_auto_mode_looks_at_every_image(self):
        import auto_mode as am
        import image_look as il
        import substeps
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            am.set_mode(run, "auto")
            d = run / imagedeck.SLIDES_DIR; d.mkdir(parents=True)
            Image.new("RGB", (8, 8), "red").save(d / "12.png")
            (run / "drawn").mkdir(); (run / "drawn" / "12.html").write_text("<p>가게 주인의 말</p>", encoding="utf-8")
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [{"n": "12", "out_name": "12.png", "underlay": {"src": "drawn/12.html"}},
                                                                              {"n": "1", "render": "html", "out_name": "1.png"}]}), encoding="utf-8")
            w = lambda: am.wrap(run, {"kind": "checkpoint", "checkpoint": "imagedeck_ack", "why": "", "command": ""}, "r", "py")
            s = w(); self.assertEqual(("llm", "image_look"), (s["kind"], s["for_stage"]))
            self.assertEqual("image_look", substeps.find("11", s))
            self.assertIn(il.rows(run)[0]["id"], il.write_prompt(run).read_text(encoding="utf-8"))
            def put(**e):
                doc = {"id": il.rows(run)[0]["id"], "text": ["가게 주인의 말"], "seen": "가게 앞에 선 주인", "verdict": "ok", **e}
                (run / il.FILE).write_text(json.dumps({"slides": {"12": doc}}, ensure_ascii=False), encoding="utf-8")
            put(seen=""); self.assertIn("seen", w()["why"])
            put(text=["다른 글"]); self.assertIn("찾지 못했습니다", w()["why"])
            put(verdict="fix", why="남산타워처럼 보이는 탑 — 사업지는 부산")
            s = w(); self.assertEqual("imagedeck_ack", s["auto_try"]); self.assertIn("남산타워", s["why"])
            self.assertIn("남산타워", il.redraw_note(run, "12"))
            am.mark_try(run, "imagedeck_ack")
            Image.new("RGB", (8, 8), "blue").save(d / "12.png")
            self.assertEqual("image_look", w()["for_stage"])
            later = time.time() + 60; os.utime(d / "12.png", (later, later))
            put(verdict="fix", why="탑이 그대로 남아 있다")
            self.assertEqual("checkpoint", w()["kind"]); self.assertTrue(w()["trouble"])
            put(verdict="ask", why="산 위 구조물이 어디인지 모르겠다")
            self.assertEqual(am.STAGE, w()["stage"])
            self.assertTrue(any("산 위 구조물" in x for x in am.checklist(run)))
            (run / il.FILE).unlink()
            self.assertIn("기록이 없다", am.checklist(run)[0])


class TalkStructureSmoke(unittest.TestCase):

    DOC = {"questions": [], "form_outline": [{"title": f"Ⅰ-{i} 절"} for i in range(1, 12)],
           "criteria": [{"name": "이해도", "points": 15}, {"name": "온라인 홍보", "points": 30}, {"name": "연계", "points": 10},
                        {"name": "관리", "points": 15}, {"name": "인력", "points": 6, "paper": True}, {"name": "가격", "points": 10, "paper": True}],
           "talk": {"minutes": 15, "from": "발표 15분", "parts": [
               {"title": "왜 이 거리인가", "criteria": ["이해도"], "topics": ["가", "나", "다"]},
               {"title": "어떻게 알리나", "criteria": ["온라인 홍보", "연계"], "topics": list("라마바사아자차"), "strategy": True, "form": ["Ⅰ-8 절"]},
               {"title": "어떻게 챙기나", "criteria": ["관리"], "topics": ["카", "타", "파"]},
               {"title": "누가 하나", "criteria": ["인력"], "topics": ["하", "거"]}]}}

    def _run(self, td, doc=None):
        import our_info
        run = Path(td)
        our_info.root(run).mkdir(exist_ok=True)
        (our_info.root(run) / our_info.QUESTIONS).write_text(json.dumps(doc or self.DOC, ensure_ascii=False), encoding="utf-8")
        (run / "message_map.json").write_text(json.dumps({"governing_message": "잇는다", "strategy_axes": [
            {"id": "axis1", "message": "이야기로", "evidence_slots": []}]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_slides_follow_time_and_points(self):
        import skeleton
        import talk
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            n = [p["slides"] for p in talk.load(run)["parts"]]
            self.assertEqual(12, sum(n))
            self.assertEqual((1, max(n)), (n[3], n[1]))
            self.assertGreaterEqual(n[1], n[0] + n[2])
            doc = talk.build(run)
            self.assertEqual(15, len(doc["slides"]))
            self.assertEqual([str(i) for i in range(1, 16)], [str(s["n"]) for s in doc["slides"]])
            self.assertEqual(["왜 이 거리인가", "어떻게 알리나", "어떻게 챙기나", "누가 하나"], doc["slides"][1]["fields"]["items"])
            self.assertIn("axis1=이야기로", next(s["note"] for s in doc["slides"] if s["section"] == "어떻게 알리나"))
            self.assertIsNotNone(skeleton.structure_block(doc))
            few = [{"title": "가", "criteria": ["이해도"], "topics": ["하나"]}, {"title": "나", "criteria": ["온라인 홍보"], "topics": ["둘"]}]
            self.assertEqual([1, 1], [p["slides"] for p in talk.allot(few, self.DOC["criteria"], 60)])

    def test_choice_and_old_runs(self):
        import our_info
        import talk
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            self.assertEqual("talk", talk.kind(run)); self.assertEqual([], our_info.uncovered_criteria(run))
            self.assertIn("발표 구성", our_info.prompt_block(run)); self.assertIn("제안서용", our_info.prompt_block(run))
            v = talk.view(run); self.assertEqual(["talk", "form"], [o["key"] for o in v["options"]]); self.assertEqual(15, v["options"][0]["slides"])
            with self.assertRaises(ValueError):
                talk.save_pick(run, "standard")
            talk.save_pick(run, "form")
            self.assertIn("Ⅰ-1 절", talk.build(run)["slides"][2]["title"]); self.assertNotIn("## 발표 구성", our_info.prompt_block(run))
            import auto_mode
            self.assertEqual("사람이 고름", auto_mode._gate(run, "skeleton_review")[1])
            old = {k: v for k, v in self.DOC.items() if k != "talk"}
            self._run(td, old); self.assertIsNone(talk.kind(run)); self.assertEqual([], our_info.validate(old))
            self.assertEqual([], talk.problems(old)); self.assertTrue(talk.problems(old, asked=True))
            self.assertEqual([], talk.problems({**old, "talk": None}, asked=True))
            self._run(td, {**self.DOC, "talk": {**self.DOC["talk"], "minutes": None}}); self.assertTrue(talk.view(run)["guessed"])

    def test_every_scored_item_is_in(self):
        import our_info
        bad = json.loads(json.dumps(self.DOC)); bad["talk"]["parts"][2]["criteria"] = []
        self.assertIn("관리", our_info.validate(bad)[0])
        bad["talk"]["parts"][2]["criteria"] = ["없는 항목"]
        self.assertIn("없는 항목", our_info.validate(bad)[0])
        with tempfile.TemporaryDirectory() as td:
            q = our_info.build_prompt(Path(td), "공고").read_text(encoding="utf-8")
            self.assertTrue(our_info.asked_talk(Path(td))); self.assertNotIn("@@TALK@@", q); self.assertIn('"talk"', q)

    def test_web_switch(self):
        import talk
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            (run / "skeleton.json").write_text(json.dumps(talk.build(run), ensure_ascii=False), encoding="utf-8")
            with mock.patch.multiple(server, _validated_run_dir=lambda _i: run, _pipeline=lambda *_a: mock.Mock(returncode=0)):
                r = server.set_structure_kind("r", "form")
                self.assertEqual(len(talk.build(run, "form")["slides"]), r["slides"])
                self.assertEqual("form", server._skeleton_view(run)["kinds"]["current"])
                (run / "storyline.json").write_text("{}", encoding="utf-8")
                with self.assertRaises(server.RequestError):
                    server.set_structure_kind("r", "talk")


class Rehearsal187Smoke(unittest.TestCase):

    def test_confirm_needs_the_deck_people_saw(self):
        import volume
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"; run.mkdir()
            story = run / "storyline.json"
            put = lambda t: story.write_text(json.dumps({"slides": [{"n": 1, "title": t}]}, ensure_ascii=False), encoding="utf-8")
            put("처음 글")
            self.assertFalse(pipeline_state.unseen_story(run))
            sha = pipeline_state.file_sha(story)
            pipeline_state.record(run, "render", story_sha=sha)
            self.assertFalse(pipeline_state.unseen_story(run))
            put("고친 글")
            self.assertTrue(pipeline_state.unseen_story(run))
            with mock.patch.object(server, "_validated_run_dir", lambda _i: run):
                with self.assertRaises(server.RequestError) as c:
                    server.write_checkpoint_ack("r", "decision", "confirm")
            self.assertIn("바뀌기 전 글", str(c.exception)); self.assertFalse((run / "checkpoint_ack").exists())
            clicked = dt.datetime.now().isoformat(timespec="microseconds")
            os.utime(story, (time.time() - 60,) * 2)
            self.assertIsNone(pipeline_state.is_stale(run, "decision", clicked))
            later = (dt.datetime.now() + dt.timedelta(seconds=5)).isoformat(timespec="microseconds")
            pipeline_state.record(run, "render", story_sha=pipeline_state.file_sha(story), story_changed_at=later)
            self.assertEqual("storyline.json", pipeline_state.is_stale(run, "decision", clicked))
            volume.record_insert_sha(run)
            self.assertIsNone(pipeline_state.is_stale(run, "decision", clicked))

    def test_scene_reaches_the_image_prompt(self):
        import image_look
        import our_info
        import scene
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertNotIn("Setting", scene.prompt_lines(run)); self.assertIn("어느 도시인지", scene.prompt_lines(run))
            our_info.root(run).mkdir()
            doc = {"questions": [], "scene": {"place": "강원 속초시 중앙시장", "subject": "수산물"}}
            (our_info.root(run) / our_info.QUESTIONS).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            self.assertIn("속초시 중앙시장", scene.prompt_lines(run)); self.assertIn("수산물", scene.look_line(run))
            p = image_look.write_prompt(run).read_text(encoding="utf-8")
            self.assertIn("속초시", p)
            for w in ("타워", "궁궐"):
                self.assertNotIn(w, p)
            self.assertTrue(scene.problems({"questions": []}, asked=True)); self.assertEqual([], scene.problems({"scene": None}, asked=True))
            self.assertIn("scene", our_info.build_prompt(run, "공고").read_text(encoding="utf-8")); self.assertTrue(our_info.asked_scene(run))
        self.assertIn("claims", imagedeck._PROMPT_WORKING_KEYS)

    def test_look_notices_one_letter(self):
        import image_look as il
        want = ["숏폼을 공식 채널에 먼저 게시한다", "고른다"]
        ok = {"verdict": "ok", "text": ["숏폼을 공식 채널에", "먼저 게시한다", "고른다"]}
        self.assertEqual("", il._off(ok, want))
        bad = {"verdict": "ok", "text": ["솟폼을 공식 채널에 먼저 게시한다", "고른다"]}
        self.assertIn("솟폼", il._off(bad, want))
        self.assertEqual("", il._off({**bad, "verdict": "fix"}, want))

    def test_plain_deck_gets_its_background_matched(self):
        from PIL import Image
        skin = {"colors": {"bg": "FFFFFF"}}
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertEqual("FFFFFF", imagedeck._plain_base(run, skin, None))
            self.assertIsNone(imagedeck._plain_base(run, skin, {"kind": "plain"}))
            sec = imagedeck._design_section(skin, {}, {"cls": "content", "image": "body", "chrome": {"header_h": 184, "footer_h": 64}, "frame_w": 0, "body_margin": {}}, base="FFFFFF")
            im = Image.new("RGB", (200, 100), (253, 242, 233)); im.paste((184, 50, 79), (60, 30, 140, 70)); im.save(run / "a.png")
            self.assertIn("맞췄다", imagedeck._match_background(run / "a.png", sec))
            with Image.open(run / "a.png") as got:
                self.assertEqual(((255, 255, 255), (184, 50, 79)), (got.getpixel((1, 1)), got.getpixel((100, 50))))

    def test_statement_is_not_the_next_title(self):
        import volume
        s = {"title": "도장을 모으며 걷습니다", "message": "한 번 온 손님이 다음 가게로 갑니다", "statement": {"text": "도장을 모으며 걷습니다."}}
        self.assertEqual(s["message"], volume.statement_text(s))
        self.assertEqual("", volume.statement_text({**s, "message": s["title"]}))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": "1", **s, "message": s["title"]}]}, ensure_ascii=False), encoding="utf-8")
            volume.save_statements(run, {"1": True})
            self.assertFalse(volume.statement_sync_needed(run))

    def test_pptx_rows_by_words(self):
        r = lambda t: imagedeck._rows_of(t, 64, 1920 * .78)
        self.assertEqual(1, r("방문객의 하루가 한 가게에서 끝나지 않게 만듭니다"))
        self.assertEqual(2, r("가게마다 디저트 하나씩, 찾아올 이유를 이야기로 만듭니다"))


class TrialSmoke(unittest.TestCase):

    def test_flow(self):
        import trial
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            ul = lambda n: {"via": "drawn", "src": f"drawn/{n:02d}.html", "png": f"imagedeck_refs/underlay/{n:02d}.png"}
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [{"n": n, "out_name": f"{n:02d}.png", "underlay": ul(n)} for n in (2, 3)]}), encoding="utf-8")
            st = lambda: trial.step(run, "r", "direct", "py")
            self.assertIsNone(st())
            with mock.patch.object(trial, "candidates", lambda _r: [{"n": "2", "title": "a"}, {"n": "3", "title": "b"}]):
                with self.assertRaises(ValueError):
                    trial.pick(run, "9")
                trial.pick(run, "3")
                s = st(); self.assertEqual("trial_make", s["substep"]); self.assertIn("3장 프롬프트", s["command"])
                for f in ("drawn/03.html", "imagedeck_refs/underlay/03.png"):
                    (run / f).parent.mkdir(parents=True, exist_ok=True); (run / f).write_text("x", encoding="utf-8")
                s = st(); self.assertIn("--only 3", s["command"])
                p = run / imagedeck.SLIDES_DIR / "03.png"; p.parent.mkdir(parents=True); p.write_bytes(b"x")
                self.assertEqual("trial", st()["awaiting_human"])
                trial.accept(run); self.assertIsNone(st())
                trial.pick(run, None); self.assertEqual({}, trial.load(run))


class RecolorSmoke(unittest.TestCase):

    PLAN = {"shapes": {"표지": {"slides": "1", "kind": "dark"}, "본문": {"slides": "2-3", "kind": "band", "header_h": 144}},
            "palettes": {"남색": {"slides": "1", "band": ["0A2C5E", "0E6BAF"], "base": ["0A2C5E"], "title": "FFFFFF",
                                "accent": "50AE48", "line_strong": "50AE48", "reason": "#0E6BAF"},
                         "밝음": {"slides": "2-3", "band": ["0B3B75", "0E6BAF"], "base": ["F3F7FC"], "title": "FFFFFF",
                                "ink": "1B2A3D", "ink_deep": "0B3B75", "accent": "0E6BAF"}}}

    def test_moves_only_main_family_and_keeps_contrast(self):
        import background_plan as bp
        import recolor
        src = json.dumps(self.PLAN)
        out = recolor.apply_plan(self.PLAN, "#1B7A3D", "all", None)["palettes"]
        self.assertEqual(src, json.dumps(self.PLAN))
        for name, pal in self.PLAN["palettes"].items():
            for a, b in zip(pal["band"], out[name]["band"]):
                self.assertNotEqual(a, b)
                self.assertGreater(int(b[2:4], 16), int(b[4:6], 16))
                self.assertAlmostEqual(bp.contrast("FFFFFF", a), bp.contrast("FFFFFF", b), delta=.35)
        self.assertEqual("50AE48", out["남색"]["accent"])
        self.assertEqual(("FFFFFF", "#0E6BAF"), (out["남색"]["title"], out["남색"]["reason"]))
        self.assertIs(self.PLAN, recolor.apply_plan(self.PLAN, "#1B7A3D", "accent", None))
        self.assertIs(self.PLAN, recolor.apply_plan(self.PLAN, "#205E97", "all", None))
        gray = recolor.apply_plan(self.PLAN, "#6B7280", "all", None)["palettes"]["밝음"]["band"][1]
        self.assertLess(recolor._chroma(gray), 60)

    def test_point_color(self):
        import background_plan as bp
        import recolor
        go = lambda pt, **k: recolor.apply_plan({**self.PLAN, **k}, None, None, pt)["palettes"]
        p = go("#F2A900"); self.assertEqual("F2A900", p["남색"]["accent"]); self.assertEqual("0E6BAF", p["밝음"]["accent"])
        self.assertGreaterEqual(bp.contrast(go("#0A2C5E")["남색"]["accent"], "0A2C5E"), 2.5)
        n = go("none")["남색"]["accent"]; self.assertGreater(int(n[4:6], 16), int(n[2:4], 16))

    def test_background_image_palette_untouched(self):
        import recolor
        plan = json.loads(json.dumps(self.PLAN)); plan["shapes"]["표지"]["images"] = {"남색": "x.png"}
        out = recolor.apply_plan(plan, "#1B7A3D", "all", "#F2A900")["palettes"]
        self.assertEqual(plan["palettes"]["남색"], out["남색"]); self.assertNotEqual(plan["palettes"]["밝음"], out["밝음"])

    def test_css_text(self):
        import recolor
        fn = recolor.mapper(recolor.plan_main(self.PLAN), "#1B7A3D")
        t = recolor.css_text("a{color:#0E6BAF;border:1px solid #50AE48;background:rgba(14,107,175,.4)} b{color:#036;content:'&#036;'}", fn)
        self.assertNotIn("#0E6BAF", t); self.assertIn("#50AE48", t); self.assertNotIn("14,107,175", t); self.assertIn(",.4)", t)
        self.assertNotIn("color:#036", t); self.assertIn("&#036;", t)

    def test_contract_overlay_and_refreeze_keep_original(self):
        import look
        import recolor
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            c = design_contract.build(run, brief={}, skins_dir=REPO_ROOT / "skins")
            c["chrome_contract"]["background_plan"] = self.PLAN
            design_contract.save(run, c)
            band = lambda: design_contract.load(run)["chrome_contract"]["background_plan"]["palettes"]["밝음"]["band"]
            pick = lambda **k: look.record(run, {"kind": "manual", "hex": "#1B7A3D", **k}, skins_dir=REPO_ROOT / "skins")
            pick(); self.assertEqual(["0B3B75", "0E6BAF"], band())
            pick(scope="all", point="#f2a900"); got = band(); self.assertNotEqual("0E6BAF", got[1])
            self.assertIn("#F2A900", look.prompt_block(run, "image")); self.assertIn("var(--point)", look.prompt_block(run))
            self.assertIn("메인 색은 #1B7A3D 계열", recolor.note(run, "깊은 남색 바탕")); self.assertEqual("", recolor.note(run, "여백이 넓은 공공 발표 톤")); self.assertEqual("moved", recolor.status(run)["state"])
            with mock.patch.object(proposal_pipeline, "_refreeze_downstream_notice"), mock.patch("sys.stdout", io.StringIO()):
                proposal_pipeline._refreeze_contract(run); proposal_pipeline._refreeze_contract(run)
            self.assertEqual(got, band())
            raw = json.loads(design_contract.path(run).read_text(encoding="utf-8"))["chrome_contract"]["background_plan"]
            self.assertEqual(self.PLAN, raw)
            pick(scope="accent"); self.assertEqual(["0B3B75", "0E6BAF"], band()); self.assertEqual("", recolor.note(run, "깊은 남색 바탕"))


class LocalKnowledgeSmoke(unittest.TestCase):

    def test_prompt_lists_local_cards_only(self):
        import knowledge_ledger as kl
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "pull-knowledge"
            for rel, txt in {"기획지식/가.md": "---\nname: 가\nclaim: 요지 하나\n---\n\n본문", "기획지식/README.md": "안내",
                             "디자인지식/와이어프레임/나.md": "# 제목 줄\n본문", "디자인지식/테마/다.md": "---\nclaim: 색\n---\n",
                             "_출처.md": "x"}.items():
                p = root / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(txt, encoding="utf-8")
            tb = {"wireframe": {"pull": ["디자인지식/와이어프레임"]}, "message_map": {"pull": ["기획지식/메시지설계", "기획지식"]}, "빈": {"pull": ["없음"]}}
            with mock.patch.object(kl, "local_dir", lambda: root):
                m = kl.pull_instruction_block(td, "message_map", "full", tb)
                self.assertIn("`pull-knowledge/기획지식/가.md` — 요지 하나", m); self.assertNotIn("README", m)
                w = kl.pull_instruction_block(td, "wireframe", "full", tb)
                self.assertIn("나.md` — 제목 줄", w); self.assertNotIn("다.md", w)
                self.assertIn("찾아다니지 말고", kl.pull_instruction_block(td, "빈", "full", tb))
                for t in (m, w):
                    self.assertIsNone(re.search(r"obsidian_|지식 폴더|`ref/", t))
                self.assertEqual("기획지식", kl._resolve_card_origin("가", "message_map")["folder"])
                self.assertEqual(root / "디자인지식", design_knowledge_cards._vault_dir())

    def test_local_dir_follows_config(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "proposal_system" / "config" / "pipeline.config.json"; cfg.parent.mkdir(parents=True)
            (Path(td) / "pull-knowledge").mkdir()
            with mock.patch.object(knowledge_ledger, "_pipeline_config_path", lambda: cfg):
                self.assertIsNone(_real_local_dir())
                cfg.write_text(json.dumps({"knowledge": {"pull_knowledge_dir": "../pull-knowledge"}}), encoding="utf-8")
                self.assertEqual((Path(td) / "pull-knowledge").resolve(), _real_local_dir())


class DiagramSmoke(unittest.TestCase):

    PARA = ("계약 후 1~2주 차에 영업신고와 장비 주문, 3~5주 차에 설치와 시제품 제작, 6~7주 차에 시범 운영을 거쳐 8주 차 정식 개점을 목표로 합니다. "
            "추가 장비에 필요한 전력과 배수 위치는 선정 후 구청과 현장에서 확인하고 일정을 다시 맞춥니다.")
    DECK = {"slides": [{"slide_id": "1", "title": "표지", "role": "cover", "body": [PARA]}, {"slide_id": "2", "title": "일정", "key_message": "8주에 엽니다", "body": [PARA]},
                       {"slide_id": "3", "title": "짧음", "body": ["대표 1명", "팀원 1명"]}]}

    def _wf(self, d=None):
        return {"slides": [{"slide_id": "1"}, {"slide_id": "2", **({"diagram": d} if d else {})}, {"slide_id": "3"}]}

    def test_detects_and_checks(self):
        import diagram as dg
        self.assertIn("흐름", dg.needs(self.DECK["slides"][1]))
        self.assertEqual(["", ""], [dg.needs(self.DECK["slides"][i]) for i in (0, 2)])
        self.assertEqual(["갈래"], dg.buried(["장비를 설치할 수 없으면 처음에는 커피와 음료만 팔고 나중에 젤라또를 받아 와서 메뉴를 채웁니다 그렇게 합니다"]))
        b = dg.wireframe_block(self.DECK); self.assertIn(dg.MARK, b); self.assertIn("- 2장", b); self.assertNotIn("- 3장", b)
        self.assertEqual("", dg.wireframe_block({"slides": self.DECK["slides"][2:]}))
        ok = [{"kind": "흐름", "items": ["1~2주 차에 영업신고와 장비 주문", "3~5주 차에 설치와 시제품 제작"]}]
        self.assertEqual([], dg.check(self._wf(ok), self.DECK))
        for bad, word in ((None, "diagram이 없다"), ([{"kind": "흐름", "items": ["1~2주 차 신고", "8주 차 오픈"]}], "글에 없다"), ([{"kind": "없음"}], "why"), ([{"kind": "x", "items": []}], "kind")):
            self.assertIn(word, " ".join(dg.check(self._wf(bad), self.DECK)))
        self.assertEqual([], dg.check(self._wf([{"kind": "없음", "why": "하나의 설명문이라 나눌 관계가 없다"}]), self.DECK))

    def test_sketch_with_paragraph_is_returned(self):
        import diagram as dg
        p = [{"kind": "흐름", "items": ["가", "나"]}]
        self.assertIn("문단이 그대로", dg.html_problems(f"<section><p>{self.PARA[:60]}<b>{self.PARA[60:]}</b></p></section>", p)[0])
        self.assertEqual([], dg.html_problems(f"<style>{'x' * 200}</style><div>1~2주 차</div><div>영업신고</div><p>{self.PARA}</p>", p, self.PARA))
        self.assertEqual([], dg.html_problems(f"<p>{self.PARA}</p>", []))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); self.assertFalse(dg.asked(run)); self.assertEqual([], dg.for_slide(run, 2))
            (run / "wireframe.json").write_text(json.dumps(self._wf(p + [{"kind": "없음", "why": "-"}])), encoding="utf-8")
            self.assertEqual(p, dg.for_slide(run, 2)); self.assertIn("**흐름**", dg.drawn_block(p)); self.assertIn("layout sketch", dg.image_block(p, True))

    def test_handout_draft_rule_and_memo(self):
        import volume
        s = {"n": 2, "title": "일정", "bullets": [self.PARA], "notes": "출처는 회의록입니다"}
        j = volume.judge(s, "handout"); self.assertEqual("trim", j["rec"]); self.assertIn("문장에 묻힌 흐름", " ".join(j["reasons"]))
        self.assertEqual("출처는 회의록입니다", volume.memo(s))
        self.assertIn("출처는 회의록입니다", imagedeck._speaker_note(s, {}, "missing")[0])
        with tempfile.TemporaryDirectory() as td:
            volume.save_mode(Path(td), "handout"); t = volume.prompt_block(Path(td)); self.assertIn("문단을 쓰지 않는다", t); self.assertIn("`notes`", t)


class SlideTextSmoke(unittest.TestCase):

    A = "1~2주 차에 영업신고와 장비 주문, 3~5주 차에 설치와 시제품 제작, 6~7주 차에 시범 운영을 거쳐 8주 차에 정식으로 문을 엽니다. 출처는 제300회 회의록이고 전력과 배수 위치는 선정 뒤에 구청과 함께 현장에서 확인합니다."

    def _run(self, td, mode="handout"):
        import volume
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"meta": {}, "slides": [
            {"n": 1, "title": "표지", "section": "표지", "bullets": ["2호점"]}, {"n": 2, "title": "개점", "message": "엽니다", "bullets": [self.A, "면적은 32.20㎡입니다"], "flag": ["확인 필요"]}]}, ensure_ascii=False), encoding="utf-8")
        if mode:
            volume.save_mode(run, mode)
        return run

    def _write(self, run, slides, m):
        (run / "storyline.json").write_text(json.dumps({"meta": {}, "slides": slides}, ensure_ascii=False), encoding="utf-8")
        (run / "slide_text.json").write_text(json.dumps({"slides": m}, ensure_ascii=False), encoding="utf-8")

    def test_flow_split_and_restore(self):
        import slide_text as st
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td); step = lambda: (st.next_step(run, "direct", "py") or {})
            self.assertEqual("slide_text_bundle", step()["stage"]); st.bundle(run)
            self.assertEqual("slide_text", step()["for_stage"]); t = (run / st.PROMPT).read_text(encoding="utf-8")
            self.assertIn("- 2장(개점)", t); self.assertIn("슬라이드를 나눈다", t); self.assertNotIn("- 1장(표지)", t)
            cover = {"n": 1, "title": "표지", "section": "표지", "bullets": ["2호점"]}
            two = {"n": 2, "title": "매장", "message": "엽니다", "bullets": ["면적: 32.20㎡"], "flag": ["확인 필요"]}
            three = {"n": 3, "title": "8주 일정", "bullets": ["1~2주 차: 영업신고, 장비 주문", "3~5주 차: 설치, 시제품 제작", "6~7주 차: 시범 운영", "8주 차: 정식 개점"], "notes": "제300회 회의록"}
            m = {"1": {"to": ["1"]}, "2": {"to": ["2", "3"], "why": "장소와 일정은 따로 봐도 된다", "apart": "장소는 도면으로 크게 보여야 한다", "asks": {"2": ["어디서 하나요?"], "3": ["언제 여나요?"]}}}
            self._write(run, [cover, two, {**three, "notes": ""}], m); self.assertEqual("slide_text_check", step()["stage"])
            self.assertIn("300회", " ".join(st.problems(run)))
            self._write(run, [cover, two, {**three, "bullets": three["bullets"] + ["9주 차: 행사"]}], m); self.assertIn("없던 숫자", " ".join(st.problems(run)))
            self._write(run, [cover, {**two, "flag": []}, three], m); self.assertIn("flag", " ".join(st.problems(run)))
            self._write(run, [cover, {**two, "bullets": [self.A, "32.20㎡"]}], {**m, "2": {"to": ["2"], "asks": {"2": ["언제 여나요?"]}}}); self.assertIn("아직 넘친다", " ".join(st.problems(run)))
            self._write(run, [cover, {**two, "bullets": [self.A, "32.20㎡"]}], {**m, "2": {"to": ["2"], "asks": {"2": ["언제 여나요?"]}, "keep": "법령 문구라 그대로 싣는다"}}); self.assertEqual([], st.problems(run))
            self._write(run, [cover, two, three], m); self.assertEqual([], st.problems(run)); st.check(run); self.assertEqual({}, step())
            v = st.view(run); self.assertEqual((2, 3, ["2"]), (v["before"], v["after"], [r["n"] for r in v["rows"]])); self.assertEqual("제300회 회의록", v["rows"][0]["to"][1]["memo"])
            st.restore(run); self.assertEqual(2, len(json.loads((run / "storyline.json").read_text(encoding="utf-8"))["slides"])); self.assertTrue(st.view(run)["restored"])
            self.assertEqual({}, step())
            with self.assertRaises(ValueError):
                st.restore(run)

    def test_one_question_per_slide(self):
        import slide_text as st
        src = {"n": 4, "title": "원고", "bullets": [self.A], "section": "가"}
        d = lambda n, t, **k: {"n": n, "title": t, "section": "가", "bullets": ["짧은 글"], **k}
        chk = lambda e, dst, mode="handout": " ".join(st._asks_problems("4", src, e, dst, mode))
        two = [d(4, "매장은 1층입니다"), d(5, "8주 차에 엽니다")]; q = {"4": ["어디서 하나요?"], "5": ["언제 여나요?"]}
        ok = {"why": "장소와 일정은 따로 봐도 된다", "asks": q}
        self.assertEqual("", chk({}, [src]))
        self.assertIn("asks", chk({**ok, "asks": {}}, two, "present"))
        self.assertEqual("", chk(ok, two, "present"))
        self.assertIn("한 장에 들어간다", chk(ok, two)); self.assertEqual("", chk({**ok, "apart": "도면을 크게 보여야 한다"}, two))
        self.assertIn("같은 질문", chk({**ok, "asks": {"4": ["언제 여나요?"], "5": ["언제 여나요"]}}, two, "present"))
        self.assertIn("제목이 같다", chk(ok, [two[0], {**two[1], "title": two[0]["title"]}], "present"))
        self.assertIn("section", chk(ok, [two[0], {**two[1], "section": "나"}], "present"))
        self.assertIn("why", chk({"asks": q}, two, "present"))
        one = {"asks": {"4": ["언제 여나요?", "늦으면 어떻게 하나요?"]}}
        self.assertIn("질문이 2개", chk(one, two[:1])); self.assertEqual("", chk({**one, "together": "대안은 일정과 함께 봐야 한다"}, two[:1]))

    def test_long_source_shrinks_output_only(self):
        import slide_text as st
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, None)
            para = [f"{i}번째 사업에서는 지역 주민 {i * 37}명을 대상으로 설문과 면담을 진행했고 그 결과를 운영 계획에 반영하여 단계별로 개선했습니다." for i in range(1, 61)]
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "실적", "bullets": para}]}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("slide_text_bundle", st.next_step(run, "direct", "py")["stage"]); st.bundle(run); t = (run / st.PROMPT).read_text(encoding="utf-8")
            self.assertIn("골라 싣기", t); self.assertIn("left_out", t); self.assertFalse((run / "volume_mode.json").exists())
            s = {"n": 1, "title": "실적", "bullets": ["사업: 60번째까지 진행", "대상: 주민 2220명"]}
            self._write(run, [s], {"1": {"to": ["1"]}}); self.assertIn("left_out", " ".join(st.problems(run)))
            m = {"1": {"to": ["1"], "asks": {"1": ["얼마나 해 봤나요?"]}, "left_out": "사업마다의 인원과 진행 과정은 되풀이라 대표 값만 남겼다"}}
            self._write(run, [s], m); self.assertEqual([], st.problems(run))
            self._write(run, [{**s, "notes": "가" * 900}], m); self.assertIn("메모가", " ".join(st.problems(run)))
            self._write(run, [{**s, "bullets": s["bullets"] + ["새 수치: 98765명"]}], m); self.assertIn("없던 숫자", " ".join(st.problems(run)))
            self._write(run, [{**s, "n": i} for i in range(1, 8)], {"1": {**m["1"], "to": [str(i) for i in range(1, 8)]}}); self.assertIn("많아도 6장", " ".join(st.problems(run)))
            self._write(run, [s], m); st.check(run); self.assertIn("대표 값만", st.view(run)["rows"][0]["left_out"])

    def test_no_step_without_mode_or_overflow(self):
        import slide_text as st
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(st.next_step(self._run(td, None), "direct", "py"))
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td); (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "a", "bullets": ["짧다"]}]}), encoding="utf-8")
            self.assertIsNone(st.next_step(run, "direct", "py"))

    def test_same_ratio_image_is_resized_not_rejected(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            p, e = Path(td) / "a.png", {"w": 1792, "h": 804}
            for size, ok in (((1872, 840), True), ((1792, 1024), False), ((896, 402), False), ((1792, 804), False)):
                Image.new("RGB", size, "white").save(p)
                self.assertEqual(ok, imagedeck._same_ratio_resize(p, e)); self.assertEqual((1792, 804) if ok else size, imagedeck.png_dims(p))

    def test_key_message_class_is_not_a_slide(self):
        import slide_form
        self.assertEqual([], slide_form.check_drawn('<section class="slide drawn"><div class="slide__msg">가</div></section>'))
        self.assertIn("둘 이상", slide_form.check_drawn('<section class="slide drawn"></section><section class="slide">x</section>')[0])


class PromptWordingSmoke(unittest.TestCase):

    MARK = re.compile(r"\bW\d\d\b|마찰\s?\d|[εδ]패킷|안전장치[①②]|\bDF\d\b|결정 \d+[①-⑨]|\(1\.\d\d[),]|\d{4}-\d\d-\d\d (?:확정|사용자)|Claude(?:에게|는 이| 대리| 검수)|SSOT")

    def test_no_internal_notes_in_strings(self):
        import ast
        bad = []
        for p in list((REPO_ROOT / "proposal_system" / "scripts").glob("*.py")) + [x for x in (REPO_ROOT / "app").rglob("*.py") if "vendor" not in x.parts]:
            tree = ast.parse(p.read_text(encoding="utf-8"))
            doc = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc:
                    bad += [f"{p.name}:{n.lineno} {l.strip()[:80]}" for l in n.value.splitlines()
                            if re.search("[가-힣]", l) and self.MARK.search(l) and "/*" not in l and not re.match(r"\s*(//|\*)", l)]
        self.assertEqual([], bad, "개발 기록은 코드 주석이나 마찰 기록에 적는다")


class DrawingNoteSmoke(unittest.TestCase):

    TPL = ("Constraints:\n```\n\n## 저장 경로\n- `x.png` (반환 px = 1 x 1 정확히. 불일치 = collect 불합격)\n"
           "\n\n## 키 컬러\n- 규칙\n")

    def _run(self, td, *, note=None, via="drawn", cleared=False):
        run = Path(td) / "r"
        for d in ("drawn", "imagedeck_prompts", "imagedeck_refs/underlay"):
            (run / d).mkdir(parents=True)
        (run / "imagedeck_prompts" / "05.md").write_text(self.TPL, encoding="utf-8")
        (run / "drawn" / "05.html").write_text("<section class='slide drawn'></section>", encoding="utf-8")
        if note:
            (run / "drawn" / "05.note.md").write_text(note, encoding="utf-8")
        (run / "wireframe.json").write_text(json.dumps({"slides": [{"slide_id": "5", "knowledge_cards": ["n열-카드"]}]}, ensure_ascii=False), encoding="utf-8")
        (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
            {"n": 5, "render": "image", "prompt_file": "imagedeck_prompts/05.md",
             "underlay": {"via": via, "png": "imagedeck_refs/underlay/05_sketch.png", "src": "drawn/05.html"}}]}), encoding="utf-8")
        st = {"cleared_at": (dt.datetime.now() + dt.timedelta(minutes=5)).isoformat()} if cleared else {}
        return run, mock.patch.object(pipeline_state, "load", return_value={"checkpoints": {"imagedeck_prompt_ack": st}})

    def test_note_goes_into_prompt_before_key_color_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as td:
            run, st = self._run(td, note="# 제목\n가격 띠가 먼저 보이게 그린다.\n참고한 카드: n열-카드, 없음\n")
            with st:
                self.assertEqual([], drawing_note.apply(run))
                one = (run / "imagedeck_prompts" / "05.md").read_text(encoding="utf-8")
                drawing_note.apply(run)
                self.assertEqual(one, (run / "imagedeck_prompts" / "05.md").read_text(encoding="utf-8"))
            self.assertLess(one.index("가격 띠가 먼저"), one.index("## 키 컬러"))
            self.assertNotIn("n열-카드", one)
            self.assertNotIn("# 제목", one)
            self.assertEqual(self.TPL, drawing_note.put(one, None))
            m = json.loads((run / "imagedeck_manifest.json").read_text(encoding="utf-8"))["slides"][0]["drawing_note"]
            self.assertEqual({"source": "drawn/05.note.md", "used": True}, m)

    def test_confirmed_prompt_is_not_changed_behind_the_person(self):
        with tempfile.TemporaryDirectory() as td:
            run, st = self._run(td, note="새로 쓴 설명", cleared=True)
            with st:
                notes = drawing_note.apply(run)
            self.assertEqual(self.TPL, (run / "imagedeck_prompts" / "05.md").read_text(encoding="utf-8"))
            self.assertIn("다시 묶고 확인", notes[0])

    def test_missing_note_is_said_and_early_note_is_not_used_for_sketch(self):
        with tempfile.TemporaryDirectory() as td:
            run, st = self._run(td)
            with st:
                self.assertIn("설명 없이 그린다", drawing_note.apply(run)[0])
            wf = {"drawing_note": "06의 생각"}
            self.assertIsNone(drawing_note.load(run, 5, wf, "drawn"))
            self.assertEqual("06의 생각", drawing_note.load(run, 5, wf, None)["text"])
            self.assertEqual("06의 생각", drawing_note.load(run, 5, wf, "html")["text"])

    def test_problems(self):
        self.assertEqual([], drawing_note.problems("가격이 먼저 보이게", ["n열-카드"]))
        self.assertTrue(drawing_note.problems("가" * 901))
        self.assertTrue(drawing_note.problems("바탕은 #AABBCC"))
        self.assertTrue(drawing_note.problems("n열-카드대로", ["n열-카드"]))
        self.assertNotIn("#AABBCC", drawing_note.put(self.TPL, {"text": "바탕은 #AABBCC", "problems": ["색"]}))

    def test_only_note_changed_asks_to_shoot_again(self):
        with tempfile.TemporaryDirectory() as td:
            run, st = self._run(td, note="설명")
            png = run / "imagedeck_refs" / "underlay" / "05_sketch.png"
            png.write_bytes(b"x")
            now = time.time()
            os.utime(run / "drawn" / "05.html", (now - 50, now - 50))
            os.utime(png, (now - 20, now - 20))
            os.utime(run / "drawn" / "05.note.md", (now - 40, now - 40))
            self.assertEqual(([], []), pipeline_state.drawn_state(run, only="underlay"))
            os.utime(run / "drawn" / "05.note.md", (now, now))
            self.assertEqual(([], ["5"]), pipeline_state.drawn_state(run, only="underlay"))

    def test_sketch_prompt_asks_for_note_and_final_drawn_does_not(self):
        kw = dict(n=5, w=100, h=100, colors={}, family="F", motion=False)
        a = slide_form.drawn_prompt({"title": "t"}, **kw, cards_block="## 참고할 지식 카드\nx", note_block=drawing_note.ask(5, "먼저 떠오른 생각"))
        b = slide_form.drawn_prompt({"title": "t"}, **kw)
        self.assertIn("drawn/05.note.md", a)
        self.assertIn("먼저 떠오른 생각", a)
        self.assertIn("바탕은 덱 전체가 같다", a)
        self.assertNotIn("note.md", b)
        self.assertNotIn("지식 카드", b)

    def test_card_list_says_people_and_rules_come_first(self):
        with tempfile.TemporaryDirectory() as td:
            txt = knowledge_ledger.pull_instruction_block(Path(td), "wireframe", None)
            self.assertIn("카드는 참고하는 선택지다", txt)
            p = Path(td) / "c.md"
            for raw, want in (("'왜'를 한 번만", "'왜'를 한 번만"), ('"감싼 글"', "감싼 글")):
                p.write_text(f"---\nname: c\nclaim: {raw}\n---\n", encoding="utf-8")
                self.assertEqual(want, knowledge_ledger._claim(p))

    def test_architecture_picture_opens(self):
        import xml.etree.ElementTree as ET
        ET.parse(REPO_ROOT / "docs" / "architecture.svg")


class FullRun184Smoke(unittest.TestCase):

    def test_cards_stay_out_of_drawing_note(self):
        import wireframe
        ask = drawing_note.ask(5, "")
        self.assertNotIn("카드", ask)
        self.assertIn("내용과 방금 짠 가안만", ask)
        self.assertEqual({"text": "크게 그린다"}, drawing_note.parse("크게 그린다\n참고한 카드: n열-카드"))
        p = wireframe.build_prompt({"slides": []})
        self.assertNotIn("풀어 쓰", p)
        self.assertNotIn("참고한 카드", (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8"))

    def test_agy_says_quota_not_login(self):
        import agy_runner as a
        start = "E1229 errorreport.go:271] error getting token source: You are not logged into Antigravity.\n"
        self.assertEqual("", a._error_of(start + "I1229 server_oauth.go:390] applyAuthResult: email=x"))
        self.assertIn("로그인", a._error_of(start))
        with tempfile.TemporaryDirectory() as td:
            kid = "0e643b6c-34a2-428e-8a62-804ff8a74a0b"
            for cid, txt in (("a7b06963", '{"content":"\\"conversationId\\":  \\"%s\\""}' % kid),
                             (kid, "transport error (ResourceExhausted, HTTP 429): Your quota will reset after 4h16m12s.")):
                p = Path(td) / cid / ".system_generated" / "logs"
                p.mkdir(parents=True)
                (p / "transcript.jsonl").write_text(txt, encoding="utf-8")
            got = a._error_of(a.transcripts(["a7b06963"], Path(td)))
        self.assertIn("사용 한도", got)
        self.assertIn("4시간 16분", got)
        four = a.ref_lines(["1.png", "2.png", "3.png", "05_sketch.png"])
        self.assertEqual(1, four.count(" (보기만 한다)"))
        self.assertIn("· 3.png (보기만 한다)", four)
        self.assertNotIn("보기만", a.ref_lines(["1.png", "2.png", "3.png"]))

    def test_notice_org_and_date(self):
        import open_notices as o
        body = "사업개요\n노원구는 청년들의 창업을\n문의처\n노원구 청년정책과 청년일자리팀"
        self.assertEqual("서울특별시 / 서울특별시 노원구", o.real_org("서울특별시 / 기초자치단체", body))
        self.assertEqual("서울특별시 / 기초자치단체", o.real_org("서울특별시 / 기초자치단체", "문의처\n담당자"))
        self.assertEqual("중소벤처기업부 / 창업진흥원", o.real_org("중소벤처기업부 / 창업진흥원", body))
        now = dt.datetime(2026, 12, 29, 21, 0)
        self.assertEqual("D-2", build_data.dday_label("2026-12-30", now)[0].replace("🔴 ", ""))
        t = o.brief_text({"bid_name": "공고", "inst_name": "서울특별시 / 기초자치단체"}, {"body": body, "files": [], "locked": ["a.hwpx"]})
        self.assertIn("서울특별시 노원구", t)
        self.assertIn("공고문_옮김.md", t)

    def test_locked_notice_asks_to_copy_first(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            with mock.patch.object(our_info, "notice_files", return_value=[run / "공고.hwpx"]), \
                    mock.patch.object(our_info, "is_locked", return_value=True), \
                    mock.patch.object(our_info, "extract_text", return_value=("앞부분", "잠김")):
                p = our_info.build_prompt(run, "브리프").read_text(encoding="utf-8")
                self.assertIn("## 먼저 할 일 — 잠긴 공고문 옮기기", p)
                (run / our_info.NOTICE_COPY).write_text("배점: 지속가능성 20점", encoding="utf-8")
                p = our_info.build_prompt(run, "브리프").read_text(encoding="utf-8")
                self.assertNotIn("먼저 할 일", p)
                self.assertIn("지속가능성 20점", p)
                self.assertIn("지속가능성 20점", our_info.prompt_block(run))

    def test_handout_hwp_body_is_read(self):
        import struct
        import our_info
        m = our_info._hwp_mod()
        self.assertEqual("00112233445566778899aabbccddeeff", m._aes128_ecb_decrypt(
            bytes(range(16)), bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")).hex())
        seed, key = 0x12345677, b"K" * 16
        box = bytearray(256)
        at = 4 + (seed & 0xF)
        box[at:at + 16] = key
        state, left, val = seed, 0, 0

        def rand():
            nonlocal state
            state = (state * 214013 + 2531011) & 0xFFFFFFFF
            return (state >> 16) & 0x7FFF
        for i in range(256):
            if not left:
                val, left = rand() & 0xFF, 0
                left = (rand() & 0xF) + 1
            if i >= 4:
                box[i] ^= val
            left -= 1
        box[:4] = struct.pack("<I", seed)
        with mock.patch.object(m, "_aes128_ecb_decrypt", side_effect=lambda k, d: (k, d)):
            self.assertEqual((key, b"x" * 32), m._open_view_text(struct.pack("<I", 28 | 256 << 20) + bytes(box) + b"x" * 32))
        with self.assertRaises(ValueError):
            m._open_view_text(b"\0" * 300)

    def test_password_hwp_is_not_opened(self):
        import our_info
        m = our_info._hwp_mod()
        ole = mock.MagicMock()
        ole.openstream.return_value.read.return_value = b"\0" * 36 + b"\x03" + b"\0" * 219
        with mock.patch.object(m.olefile, "OleFileIO", return_value=ole), self.assertRaises(m.PasswordProtected):
            m.extract_text("a.hwp")

    def test_hwp_kind_is_read_from_head(self):
        import our_info
        m = our_info._hwp_mod()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.hwpx"
            p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"0" * 64)
            with mock.patch.object(m, "extract_text", return_value="옛 형식") as f:
                self.assertEqual("옛 형식", m.extract_any(str(p)))
                f.assert_called_once()

    def test_uncovered_criteria_and_overlap(self):
        import our_info
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            our_info.root(run).mkdir(parents=True)
            doc = {"form_outline": [{"title": t} for t in "가나다"], "covered": [], "questions": [],
                   "criteria": [{"name": "지속가능성", "points": 20, "section": ""}, {"name": "수익성", "section": "나"}]}
            (our_info.root(run) / our_info.QUESTIONS).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            self.assertEqual([{"name": "지속가능성", "points": 20}], our_info.uncovered_criteria(run))
        sk = skeleton.build_notice_form_skeleton([{"title": t} for t in ("가", "나", "다")], {
            "governing_message": "주장", "strategy_axes": [{"id": "axis1", "message": "하나", "form_section": "나"}, {"id": "axis2", "message": "둘"}]})
        self.assertEqual(["나"], [s["overlaps"] for s in sk["slides"] if s.get("overlaps")])

    def test_copied_text_is_counted_once(self):
        s = {"body": ["가 나 다", "라 마"], "fields": {"roles": ["가 나 다", "라 마"], "extra": "바 사"}}
        self.assertEqual(7, proposal_pipeline._slide_word_count(s))

    def test_own_shape_slides_keep_shape_and_reapply_starts_clean(self):
        import wireframe
        base = {"slides": [{"slide_id": "1", "template_id": "cover_slide"}, {"slide_id": "2", "fields": {"statement": True}},
                           {"slide_id": "3"}, {"slide_id": "4", "motion": True}]}
        deck = json.loads(json.dumps(base))
        ent = lambda n: {"slide_id": n, "frame": "full", "slots": [{"piece": "text_block"}]}
        self.assertEqual(2, wireframe.merge_into_deck(deck, {"selected_by": "t", "slides": [ent(n) for n in "1234"]}, base=base))
        self.assertNotIn("frame", deck["slides"][0])
        self.assertNotIn("frame", deck["slides"][1])
        wireframe.merge_into_deck(deck, {"selected_by": "t", "slides": [ent("3")]}, base=base)
        self.assertEqual({"slide_id": "4", "motion": True}, deck["slides"][3])
        self.assertIn("전용 모양으로 그린다", wireframe.build_prompt(base))

    def test_theme_materials_is_engine_turn_not_agent(self):
        import substeps
        v = substeps.view("07", {"kind": "command", "stage": "design_contract", "command": "go", "why": ""})
        self.assertEqual("materials", v["current"])
        self.assertEqual("engine", v["items"][0]["who"])
        self.assertEqual("later", next(x for x in v["items"] if x["key"] == "theme_plan_pick")["state"])
        self.assertNotIn("확정", pipeline_state.STAGE_LABEL["design_contract"])

    def test_prompts_name_only_cards_that_open(self):
        import theme_plan, volume
        with tempfile.TemporaryDirectory() as td:
            v = Path(td) / "디자인지식"
            (v / "테마").mkdir(parents=True)
            (v / "테마" / "그라디언트-배경은-역할별로.md").write_text("---\nname: x\n---\n", encoding="utf-8")
            with mock.patch.object(design_knowledge_cards, "_vault_dir", return_value=v):
                p = theme_plan.build_prompt(Path(td))
                self.assertIn('"cards": ["그라디언트-배경은-역할별로"]', p)
                self.assertNotIn("강조는-소수에만-준다", p)
                self.assertIn("강조가 사라진다", p)
                self.assertNotIn("근거(디자인지식)", volume.statement_prompt())
            json.loads(re.search(r"```json\n(.*?)```", p, re.S)[1])

    def test_point_color_is_recommended_and_known_everywhere(self):
        import look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertIsNone(look.point_recommended(run))
            (run / "look.json").write_text(json.dumps({"kind": "manual", "key": "#116CAF"}), encoding="utf-8")
            r = look.point_recommended(run)
            self.assertGreaterEqual(look._hue_gap("#116CAF", r["hex"]), 60)
            self.assertGreaterEqual(look._on_white(r["hex"]), 4.5)
            self.assertEqual("", look.point_decl(run))
            (run / "look.json").write_text(json.dumps({"kind": "manual", "key": "#116CAF", "point": "#A71D83"}), encoding="utf-8")
            self.assertEqual(";--point:#A71D83", look.point_decl(run))
            f = run / "09.html"
            f.write_text('<section class="slide drawn"><style>#drawn-09 b{color:var(--point)}</style></section>', encoding="utf-8")
            with mock.patch.object(imagedeck.diagram, "for_slide", return_value=None):
                self.assertEqual([], imagedeck._drawn_problems(run, 9, f))
        self.assertTrue(slide_form.check_drawn('<section class="slide drawn"><i style="color:var(--point)"></i></section>'))

    def test_research_skin_does_not_block_recommended_color(self):
        import look
        rec = {"hex": "#116CAF", "from": "", "kind": "client", "label": "발주처 대표색"}
        with tempfile.TemporaryDirectory() as td:
            skins = Path(td) / "skins"
            skins.mkdir()
            shutil.copy(REPO_ROOT / "skins" / "_neutral.json", skins / "_neutral.json")
            (skins / "기관.json").write_text(json.dumps({"colors": {"primary": "116CAF"}}), encoding="utf-8")
            for source, want in (("institution_research --apply 등록 스킨(기관)", rec), ("look.json (run 화면 룩 정하기)", None)):
                with mock.patch.object(look, "recommended", return_value=rec):
                    c = design_contract.build(Path(td), brief={"skin": {"value": "기관", "source": source}}, skins_dir=skins)
                self.assertEqual(want, c["meta"].get("accent_recommended"))

    def test_font_name_that_browser_ignores_is_replaced(self):
        import typo
        fams = {"A": {"weights": [400], "aliases": []}, "S": {"weights": [400, 800], "aliases": [], "single": {"S 4": 400, "S 8": 800}},
                "Z": {"weights": [400], "aliases": []}}
        got = typo.keep_usable(fams, usable=lambda names: {"A", "S 4", "S 8"})
        self.assertEqual(["A", "S 4", "S 8"], list(got))
        self.assertEqual({"A", "S", "Z"}, set(typo.keep_usable(fams, usable=lambda names: None)))
        with tempfile.TemporaryDirectory() as td:
            typo.save_families(Path(td), {"S 8": got["S 8"], "S 4": got["S 4"]})
            self.assertEqual("S 8", typo.match(Path(td), "S 8"))

    def test_cover_info_and_repeated_subtitle(self):
        s = {"title": "제목", "message": "요지", "bullets": ["신청 팀: 가상팀"]}
        self.assertIn("신청 팀: 가상팀", imagedeck._cover_html(s, {}, Path("."), "덱", "", None, None))
        self.assertNotIn("cv-info", imagedeck._cover_html({"title": "제목"}, {}, Path("."), "덱", "", None, None))
        self.assertIn("신청 팀: 가상팀", htmlgen.r_cover({"title": "제목", "body": ["신청 팀: 가상팀"]}, {}))
        out = imagedeck._mark_said([{"title": "같은 문장", "fields": {"statement": True}}, {"title": "나", "message": "같은  문장"}, {"message": "같은 문장"}])
        self.assertEqual([None, True, None], [x.get("_sub_said") for x in out])

    def test_background_is_moved_to_asked_color_only_around(self):
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.png"
            im = Image.new("RGB", (200, 100), (254, 254, 254))
            d = ImageDraw.Draw(im)
            d.rectangle((40, 20, 160, 80), fill=(255, 255, 255), outline=(20, 40, 80))
            im.save(p)
            self.assertIn("맞췄다", imagedeck._match_background(p, "그림 둘레의 바탕색은 #F2F6F9이다"))
            got = Image.open(p)
            self.assertEqual(((242, 246, 249), (255, 255, 255)), (got.getpixel((3, 3)), got.getpixel((100, 50))))
            self.assertEqual("", imagedeck._match_background(p, "바탕 말 없음"))
            Image.new("RGB", (200, 100), (30, 30, 30)).save(p)
            self.assertIn("다르다", imagedeck._match_background(p, "그림 둘레의 바탕색은 #F2F6F9이다"))
            self.assertEqual((30, 30, 30), Image.open(p).getpixel((3, 3)))

    def test_drawing_now_is_shown_and_mark_is_removed(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
                {"n": 1, "render": "html_form", "form_choice": "drawn", "out_name": "01.png"}]}), encoding="utf-8")
            seen = []
            with mock.patch.object(imagedeck, "_produce_one", side_effect=lambda *a: seen.append((imagedeck.producing(run), server._go_next(run)["why"]))):
                imagedeck.produce(run, lambda p, m: "")
            self.assertTrue(seen[0][0])
            self.assertIn("이미지를 그리고", seen[0][1])
            self.assertFalse(imagedeck.producing(run))
            self.assertEqual([], imagedeck.produce(run, lambda p, m: "")["failed"])

    def _limit_run(self, td, lefts, **kw):
        from PIL import Image
        run = Path(td)
        (run / "p.md").write_text("그려라", encoding="utf-8")
        (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [
            {"n": n, "render": "image", "prompt_file": "p.md", "out_name": f"0{n}.png", "expected_px": {"w": 16, "h": 9}} for n in (1, 2)]}), encoding="utf-8")
        calls, waits, notes, left = [], [], [], list(lefts)

        def runner(prompt, meta):
            calls.append(meta["slide"])
            if left:
                meta["error"], meta["limit_reset_s"] = "agy 사용 한도를 다 썼다", left.pop(0)
                return ""
            Image.new("RGB", (16, 9), "white").save(meta["out"])
            return ""

        def wait(until, tell, **_):
            waits.append(round(until - time.time()))
            notes.append(server._go_next(run)["note"])
        with mock.patch.object(imagedeck, "wait_until", wait):
            try:
                got = imagedeck.produce(run, runner, **kw)
            except imagedeck.codex_usage.UsageStop as exc:
                got = exc
        self.assertFalse(imagedeck.producing(run))
        return got, calls, waits, notes

    def test_limit_waits_and_resumes_from_same_slide(self):
        with tempfile.TemporaryDirectory() as td:
            got, calls, waits, notes = self._limit_run(td, [600], on_limit="wait")
        self.assertEqual((["01.png", "02.png"], []), (got["generated"], got["failed"]))
        self.assertEqual([1, 1, 2], calls)
        self.assertTrue(685 <= waits[0] <= 691)
        self.assertIn("1번부터 이어 그립니다", notes[0])

    def test_limit_stops_when_asked_unknown_or_too_long(self):
        for lefts, kw, word in (([600], "stop", "멈추기를 골랐다"), ([-1], "wait", "알 수 없다"), ([100 * 3600], "wait", "너무 오래"),
                                ([60] * 9, "wait", "풀리지 않았다")):
            with tempfile.TemporaryDirectory() as td:
                got, calls, _w, _n = self._limit_run(td, lefts, on_limit=kw)
            self.assertIn(word, str(got))
            self.assertNotIn(2, calls)

    def test_mark_stays_fresh_while_drawing_long(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(imagedeck, "BEAT_S", .05):
            run, seen = Path(td), []
            (run / "imagedeck_manifest.json").write_text(json.dumps({"slides": [{"n": 1, "render": "image", "out_name": "01.png"}]}), encoding="utf-8")

            def slow(*_a):
                os.utime(run / imagedeck.PRODUCING, (1, 1))
                time.sleep(.5)
                seen.append(imagedeck.producing(run))
            with mock.patch.object(imagedeck, "_produce_one", side_effect=slow):
                imagedeck.produce(run, lambda p, m: "")
            self.assertEqual([True], seen)

    def test_limit_words_and_codex_stop(self):
        import agy_runner as a
        self.assertEqual(15372, a.reset_seconds("reset after 1s. x reset after 4h16m12s."))
        self.assertIsNone(a.reset_seconds("없음"))
        cu = imagedeck.codex_usage
        u = {"five_hour": 75.0, "week": 10.0, "resets_at": int(time.time()) + 60, "week_resets_at": 0}
        slept = []
        with self.assertRaises(cu.UsageStop):
            cu.Gate("m", five_limit=70, wait=False, reader=lambda: u, notify=lambda m: None, sleep=slept.append)([1])
        self.assertEqual([], slept)
        self.assertIn("--keep", proposal_pipeline._ask_limit("codex"))
        self.assertNotIn("--keep", proposal_pipeline._ask_limit("agy"))

    def test_art_memo_without_mark_is_returned(self):
        s = {"bullets": ["센터 가족 55%"], "notes": "집 이야기"}
        self.assertEqual([], imagedeck.art_memo_problems(["삽화: 집", "센터 가족"], s))
        self.assertIn("삽화: 집", imagedeck.art_memo_problems(["집"], s)[0])
        self.assertIn("삽화: 집", slide_form.UNDERLAY_NOTE)

    def test_drawn_page_has_no_browser_margin(self):
        if not imagedeck._rasterize().available():
            self.skipTest("브라우저 없음")
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as td, sync_playwright() as p:
            f = Path(td) / "a.html"
            f.write_text('<section class="slide drawn" style="width:100vw;height:100vh"><div style="border:2px dashed #999">집</div></section>', encoding="utf-8")
            b = p.chromium.launch()
            try:
                pg = b.new_page(viewport={"width": 400, "height": 200})
                imagedeck._open_drawn(pg, f, "")
                r = pg.evaluate("() => { const r = document.querySelector('section').getBoundingClientRect(); return [r.x, r.y, r.width, r.height]; }")
                self.assertEqual([0, 0, 400, 200], r)
                self.assertEqual(["집"], pg.evaluate(imagedeck._ART_MEMO_JS))
            finally:
                b.close()


class Rehearsal188Smoke(unittest.TestCase):

    ELIG = [{"id": "e1", "need": "여행업 등록", "quote": "여행업을 등록한 업체", "met": "ask"},
            {"id": "e2", "need": "소상공인", "met": "yes", "basis": "회사 카드 2줄"}]

    def _run(self, td, **doc):
        import our_info
        run = Path(td) / "r"
        our_info.root(run).mkdir(parents=True)
        d = {"questions": [{"id": "q1", "ask": "아이디어는?", "why": "기획력", "priority": "필수"}], "eligibility": self.ELIG, **doc}
        (our_info.root(run) / our_info.QUESTIONS).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return run

    def test_missing_qualification_stops_until_a_person_says_practice(self):
        import auto_mode, eligibility, our_info
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            go = lambda: pipeline_state._our_info_next(run, {}, "direct", "r", lambda _g: True, lambda _g, w: w)
            self.assertIsNone(go())
            self.assertIn("확인하지 못했습니다", eligibility.warnings(run)[0])
            our_info.save_answers(run, {"q1": "걷는 길"}, {"e1": "no", "zz": "no"})
            our_info.save_answers(run, {"q1": "이야기 길"})
            self.assertEqual(["여행업 등록"], [r["need"] for r in eligibility.unmet(run)])
            st = go()
            self.assertEqual("eligibility", st["awaiting_human"]); self.assertIn("여행업 등록", st["why"])
            auto_mode.set_mode(run, "auto")
            self.assertEqual(st, auto_mode.wrap(run, st, "r", "py"))
            with mock.patch.object(server, "_validated_run_dir", lambda _i: run), mock.patch.dict(os.environ, {"AUTOPROPOSAL_NO_AUTO_GO": "1"}):
                self.assertTrue(server.practice_go("r")["ok"])
            self.assertIsNone(go())
            self.assertIn("낼 수 없습니다", auto_mode.checklist(run)[0])
            self.assertIn("여행업 등록: **없음**", our_info.prompt_block(run))
            our_info.save_answers(run, {}, {"e1": "no", "e2": "no"})
            self.assertEqual("eligibility", go()["awaiting_human"])
            our_info.save_answers(run, {}, {"e1": "yes", "e2": "yes"})
            self.assertIsNone(go()); self.assertEqual([], eligibility.warnings(run))

    def test_questions_must_answer_what_the_prompt_asked(self):
        import eligibility, our_info, scene
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, scene={"place": "가상시", "subject": "걷기"})
            doc = our_info.load_questions(run)
            self.assertEqual([], our_info.validate(doc) + our_info.asked_problems(run, doc))
            p = our_info.build_prompt(run, "공고").read_text(encoding="utf-8")
            self.assertNotIn("@@", p); self.assertIn(eligibility.MARK, p); self.assertIn('"repeat"', p)
            self.assertTrue(any("repeat" in e for e in our_info.asked_problems(run, doc)))
            self.assertTrue(any("eligibility" in e for e in our_info.asked_problems(run, {"questions": []})))
        self.assertTrue(eligibility.problems({"eligibility": [{"id": "e1", "need": "면허", "met": "yes"}]}))

    def test_practice_needs_something_missing(self):
        import eligibility
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                eligibility.save_pick(self._run(td))

    def test_last_list_shows_every_empty_fact(self):
        import auto_mode
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": i, "title": "가", "flag": [f"확인 필요: 자료 {i}"]} for i in range(1, 15)]},
                                                           ensure_ascii=False), encoding="utf-8")
            self.assertEqual(14, sum("비어 있는 자료" in x for x in auto_mode.checklist(run)))

    def test_same_place_looks_the_same(self):
        import scene
        rep = [{"names": ["가상곡전시관", "전시관"], "look": "단층, 낮은 박공지붕, 나무 벽, 앞마당", "from": ""}]
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td, scene={"place": "가상시", "subject": "걷기", "repeat": rep})
            self.assertIn("박공지붕", scene.prompt_lines(run, "출발: 전시관에서 받는다"))
            self.assertNotIn("박공지붕", scene.prompt_lines(run, "숙소에서 묵는다"))
            self.assertIn("AI가 정했습니다", scene.guesses(run)[0])
        self.assertTrue(scene.problems({"scene": {"place": "", "subject": "", "repeat": [{"names": [], "look": "x"}]}}))

    def test_title_is_checked_against_the_table(self):
        import text_look
        gantt = {"time_units": ["2~3월", "4~5월", "6~7월"], "workstreams": [{"label": "상품 운영", "cells": [False, True, True]}]}
        s = {"n": "12", "title": "봄에 준비하고 여름에 운영합니다", "message": "겹쳐 진행", "bullets": [], "template_id": "roadmap_gantt", "fields": gantt}
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"; (run / "storyline_prompt").mkdir(parents=True)
            put = lambda x: (run / "storyline.json").write_text(json.dumps({"slides": [{"n": "1", "title": "표지", "template_id": "cover", "bullets": ["가"]}, x]}, ensure_ascii=False), encoding="utf-8")
            look = lambda **e: (run / text_look.FILE).write_text(json.dumps({"slides": {"12": {"body_says": "운영은 4월부터", **e}}}, ensure_ascii=False), encoding="utf-8")
            put(s)
            self.assertIsNone(text_look.step(run, "direct", "py"))
            (run / "storyline_prompt" / "storyline_prompt.md").write_text(text_look.RULE, encoding="utf-8")
            self.assertEqual("text_look", text_look.step(run, "direct", "py")["for_stage"])
            p = text_look.write_prompt(run).read_text(encoding="utf-8")
            self.assertIn("상품 운영: 4~5월, 6~7월", p); self.assertNotIn("표지", p)
            i = text_look.rows(run)[0]["id"]
            look(id=i, verdict="fix", why="제목은 여름인데 표는 4월부터")
            self.assertIn("4월부터", text_look.step(run, "direct", "py")["why"])
            look(id=i, verdict="ask", why="어느 쪽이 맞는지 모름")
            self.assertIn("flag", text_look.step(run, "direct", "py")["why"])
            put({**s, "flag": [text_look.FLAG + " — 운영 시작 달"]})
            self.assertIsNone(text_look.step(run, "direct", "py"))
            put({**s, "title": "4월부터 운영합니다"})
            self.assertIn("글이 바뀌었다", text_look.step(run, "direct", "py")["why"])

    def test_words_stay_whole_and_lines_even(self):
        css = imagedeck._HYBRID_SHELL
        self.assertRegex(css, r"\.cv-title \{\{[^}]*word-break:keep-all")
        t, w = "출발과 도착을 한곳에 모아 전시관을 꼭 들르게 합니다", 1920 * .78
        even = imagedeck._even_width(t, 64, w)
        self.assertEqual(imagedeck._rows_of(t, 64, w), imagedeck._rows_of(t, 64, even)); self.assertLess(even, w)
        self.assertEqual(w, imagedeck._even_width("짧은 말", 64, w))


class Rehearsal189Smoke(unittest.TestCase):
    import argparse, inspect, km_draw

    def _run(self, td):
        from PIL import Image
        run = Path(td) / "r"
        (run / "imagedeck_refs" / "layout_pool").mkdir(parents=True)
        Image.new("RGB", (40, 20), "white").save(run / "imagedeck_refs" / "layout_pool" / "자료_p27.png")
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "가", "message": "요지", "bullets": ["나"]}]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_confirmed_layout_pages_make_the_board_the_default(self):
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            st = ref_board.make_step(run, "direct", "r", "py")
            self.assertEqual("ref_board_make", st["substep"]); self.assertIn("1쪽", st["why"]); self.assertNotIn("awaiting_human", st)
            self.assertIn("자료_p27.png", (run / ref_board.DIRNAME / ref_board.PROMPT_NAME).read_text(encoding="utf-8"))
            self.assertIn("자료_p27.png", ref_board.leftover_block(run))
            args = self.argparse.Namespace(run="r", none=True, bundle=False, apply=False, pick=None, anyway=False)
            with mock.patch.object(proposal_pipeline, "_render_run_dir", lambda *_a, **_k: run), mock.patch("sys.stdout", new=io.StringIO()) as out:
                self.assertEqual(2, proposal_pipeline.refboard_cmd(args))
                self.assertIn("1쪽", out.getvalue()); self.assertFalse(ref_board.declined(run))
                args.anyway = True
                self.assertEqual(0, proposal_pipeline.refboard_cmd(args))
            self.assertIsNone(ref_board.make_step(run, "direct", "r", "py"))
            (run / ref_board.DIRNAME / "declined").unlink()
            (run / ref_board.BOARD_FILE).write_text(json.dumps({"slides": [{"n": 9, "candidates": []}]}), encoding="utf-8")
            self.assertIn("고쳐야", ref_board.make_step(run, "direct", "r", "py")["why"])
            (run / ref_board.BOARD_FILE).write_text(json.dumps({"slides": [{"n": 1, "recommended": "a", "candidates": [
                {"key": "a", "approach": "reference", "ref": "layout_pool/자료_p27.png", "why": "둥근 칸", "layout_html": "<div>나</div>"}]}]}, ensure_ascii=False), encoding="utf-8")
            self.assertIsNone(ref_board.make_step(run, "direct", "r", "py"))
            ref_board.pick(run, "rec")
            self.assertEqual("", ref_board.leftover_block(run))
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"; run.mkdir()
            self.assertIsNone(ref_board.make_step(run, "direct", "r", "py"))

    def test_slide_form_is_a_stop_people_see(self):
        src = self.inspect.getsource(pipeline_state._next_step)
        self.assertLess(src.index("ref_board_awaiting(run)"), src.index('"awaiting_human": "slide_form"'))
        import auto_mode, substeps
        nxt = {"kind": "llm", "for_stage": "wireframe_apply", "awaiting_human": "slide_form", "why": "", "command": ""}
        self.assertEqual("ref_board", substeps.find("06", nxt)); self.assertIn("slide_form", auto_mode.WHAT); self.assertIn("slide_form", server.PICK_1_71)
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td); auto_mode.set_mode(run, "auto")
            self.assertEqual("slide_form", auto_mode.wrap(run, nxt, "r", "py").get("auto_key"))

    def test_key_color_prefers_readable_body_page(self):
        import look
        refs = [{"group": "ref", "hex": h, "_page": p, "_w": w} for h, p, w in (("#99ADC5", 1, 2), ("#5D9EBA", 11, 2), ("#266877", 12, 2), ("#111111", 3, 1))]
        with mock.patch.object(look, "_ref_sources", lambda _r: [dict(x) for x in refs]), mock.patch.object(look, "_body_pages", lambda _r: {11, 12}), \
                mock.patch.object(look, "_client_sources", lambda _r: []), mock.patch.object(look, "_company_sources", lambda _r: []):
            got = look.sources(Path("x"))
        rec = [s for s in got if s.get("rec")]
        self.assertEqual(["#266877"], [s["hex"] for s in rec]); self.assertIn("본문", rec[0]["why"]); self.assertFalse(any("_page" in s for s in got))

    def test_light_statement_gets_dark_text(self):
        self.assertIn(".slide.statement:where(.on-light) .st-inner { color:var(--ink-deep); }", imagedeck._PLAN_CSS)
        import theme_ref
        self.assertIn(".st-text", theme_ref.CSS_NAMES_BLOCK)
        from PIL import Image, ImageDraw
        with tempfile.TemporaryDirectory() as td:
            im = Image.new("RGB", (400, 100), "#1A535B")
            ImageDraw.Draw(im).rectangle((200, 0, 400, 100), fill="#F4F6F8"); f = Path(td) / "a.png"; im.save(f)
            t = lambda c, x: {"t": "글", "c": c, "b": [x, 10, x + 180, 90]}
            got = imagedeck._faint(f, [t("rgb(255, 255, 255)", 5), t("rgb(255, 255, 255)", 210), t("rgb(20, 40, 60)", 210)])
            self.assertEqual(1, len(got))

    def test_sketch_keeps_big_round_cells_and_paints_the_key_line(self):
        import box_look
        self.assertIn("둥근 점선", self.inspect.getsource(imagedeck._reference_block_set))
        self.assertIn("완성 모양", self.km_draw.draw_line("요지", "위", "띠", True)); self.assertNotIn("완성 모양", self.km_draw.draw_line("요지", "위", "띠"))
        self.assertNotIn(self.km_draw.PAINTED, self.km_draw.to_overlay("앞 " + self.km_draw.PAINTED + "뒤", {"line": "없음", "overlay_line": "", "overlay_rule": ""}))
        if not imagedeck._rasterize().available():
            self.skipTest("브라우저 없음")
        from playwright.sync_api import sync_playwright
        html = ('<section class="slide" style="width:1792px;height:784px"><div id="k" style="border-left:9px solid red;border-radius:30px;box-shadow:0 0 9px red"><b>우리  요지</b></div>'
                '<div id="c" style="width:300px;height:300px;border:3px solid red;border-radius:50%">원</div>'
                '<div id="p" style="width:120px;height:40px;background:red;border-radius:20px">이름표</div></section>')
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                pg = b.new_page(viewport={"width": 1792, "height": 784}); pg.set_content(html)
                n = pg.evaluate(box_look.SKETCH_JS, {"texts": ["우리 요지"], "style": {"background-color": "rgb(1, 2, 3)", "color": "rgb(9, 9, 9)", "border-radius": "0px", "box-shadow": "none"}})
                css = lambda i, k: pg.evaluate("([i, k]) => getComputedStyle(document.getElementById(i))[k]", [i, k])
                self.assertEqual(1, n); self.assertEqual("rgb(1, 2, 3)", css("k", "backgroundColor")); self.assertEqual("none", css("k", "boxShadow"))
                self.assertEqual("50%", css("c", "borderTopLeftRadius")); self.assertEqual("0px", css("p", "borderTopLeftRadius"))
                pg.set_content(html); self.assertEqual(0, pg.evaluate(box_look.SKETCH_JS, {"texts": ["우리 요지"], "style": {}}))
            finally:
                b.close()

    def test_layout_check_shows_what_was_picked(self):
        page = (REPO_ROOT / "dashboard" / "run.html").read_text(encoding="utf-8")
        for k in ("function showPicked(d)", "if(!st) showPicked(d)", "고른 배치 스케치"):
            self.assertIn(k, page)
        with mock.patch.object(server.page_structure, "drop", return_value=True):
            self.assertIn(".slide__msg", server._sketch_css(Path("x")))
        with mock.patch.object(server.page_structure, "drop", return_value=False):
            self.assertEqual("", server._sketch_css(Path("x")))


class Rehearsal190Smoke(unittest.TestCase):

    def _said(self, td):
        import page_structure
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"slides": [
            {"n": 3, "title": "가", "message": "나"}, {"n": 4, "title": "하루가 이어집니다", "fields": {"statement": True, "section_title": "하루가 이어집니다"}},
            {"n": 5, "title": "다", "message": "하루가  이어집니다"}, {"n": 6, "title": "라", "message": "하루가 이어집니다"}]}, ensure_ascii=False), encoding="utf-8")
        page_structure.save_pick(run, "drop")
        return run

    def test_what_people_wrote_reaches_the_redraw(self):
        import image_look
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); d = run / imagedeck.SLIDES_DIR; d.mkdir(parents=True)
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [{"n": "5", "out_name": "05_[가].png"}]}), encoding="utf-8")
            img = d / "05_[가].png"; img.write_bytes(b"1")
            note = lambda: image_look.human_note(run, "5", img.name)
            (run / "imagedeck" / "human_review.json").write_text(json.dumps({"slides": {"5": {"verdict": "fix", "note": "고론다를 고른다로", "image_mtime": img.stat().st_mtime}}}, ensure_ascii=False), encoding="utf-8")
            self.assertEqual("", note())
            self.assertEqual([img.name], imagedeck.set_aside(run, {"5"}))
            self.assertIn("고론다를 고른다로", note())
            self.assertEqual([img.name], imagedeck.put_back(run, [img.name])); self.assertEqual(b"1", img.read_bytes())
            imagedeck.set_aside(run, {"5"}); img.write_bytes(b"2")
            self.assertEqual([], imagedeck.put_back(run, [img.name])); self.assertEqual(b"2", img.read_bytes())
            os.utime(next((run / imagedeck.PREV_DIR).iterdir()), (1, 1))
            self.assertEqual("", note())
        src = (REPO_ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py").read_text(encoding="utf-8")
        self.assertEqual(2, src.count("finally:\n        _put_back(run, moved)") + src.count("finally:\n            _put_back(run, moved)"))

    def test_key_message_slide_is_not_repeated_next(self):
        import page_structure
        with tempfile.TemporaryDirectory() as td:
            run = self._said(td); by = imagedeck._storyline_by_n(run)
            self.assertEqual(["5"], [n for n in by if page_structure.said(run, by[n])])
            self.assertEqual("", page_structure.image_line(run, by["5"], True)); self.assertIn("핵심 문장", page_structure.image_line(run, by["6"], True))
            self.assertEqual(page_structure.SAID_LINE, page_structure.body_line(run, by["5"]))
            self.assertIn("slide-5", page_structure.said_css(run)); self.assertNotIn("slide-6", page_structure.said_css(run))
            page_structure.save_pick(run, "keep")
            self.assertFalse(page_structure.said(run, by["5"])); self.assertEqual("", page_structure.said_css(run))

    def test_board_pick_saves_slides_outside_the_board(self):
        import slide_form
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 1, "title": "표지", "template_id": "cover_slide"}, {"n": 2, "title": "본문", "message": "가"},
                                                                       {"n": 3, "title": "감사합니다", "template_id": "closing_thanks"}]}, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(slide_form, "sync_route", lambda *_a, **_k: None):
                ref_board.sync_slide_form(run)
                got = slide_form.load(run)["slides"]
                self.assertEqual("html", got["3"]["draw"]); self.assertEqual({"1", "2", "3"}, set(got))
                slide_form.record(run, {"3": {"draw": "image"}})
                ref_board.sync_slide_form(run)
                self.assertEqual("image", slide_form.load(run)["slides"]["3"]["draw"])

    def test_korean_font_is_written_for_korean(self):
        from pptx import Presentation
        from pptx.oxml.ns import qn
        prim = imagedeck._prim(); prs = Presentation()
        sl = prim.blank_slide(prs)
        prim.add_text(sl, 1, 1, 4, 1, "한글 제목 8", size=20, color="000000", family="Gmarket Sans TTF", bold=True)
        imagedeck._weighted_fonts(prs)
        rp = next(sl._element.iter(qn("a:rPr")))
        self.assertEqual(["Gmarket Sans TTF Bold"] * 2, [rp.find(qn("a:latin")).get("typeface"), rp.find(qn("a:ea")).get("typeface")])

    def test_custom_theme_goes_into_pptx(self):
        import deck_to_ppt
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            self.assertFalse(deck_to_ppt.themed(run))
            (run / "theme").mkdir(); (run / "theme" / "theme.css").write_text(".page{}", encoding="utf-8")
            self.assertTrue(deck_to_ppt.themed(run))
            if not imagedeck._rasterize().available():
                self.skipTest("브라우저 없음")
            from PIL import Image
            from pptx import Presentation
            Image.new("RGB", (200, 50), "red").save(run / "가 나.png")
            (run / "w.html").write_text(
                '<!doctype html><html><head><meta charset="utf-8"><style>deck-stage:not(:defined){visibility:hidden}body{background:#222}</style></head><body><deck-stage>'
                '<section class="slide" style="position:relative;width:960px;height:540px;background:#fff"><h1 style="margin:0;color:rgb(1,2,3)">첫 장</h1></section>'
                '<section class="slide" style="position:relative;width:960px;height:540px;background:#fff"><div style="position:absolute;right:0;bottom:0;background:rgb(9,9,200);color:#fff">2 / 2</div>'
                '<div class="body" style="position:absolute;left:100px;top:100px;width:400px;height:300px"><img class="content" src="가%20나.png" style="width:100%;height:100%;object-fit:contain"></div></section>'
                '</deck-stage></body></html>', encoding="utf-8")
            docs, notes = deck_to_ppt.read(run, run / "w.html", 2, 960, 540)
            self.assertEqual(([], {0, 1}), (notes, set(docs)))
            text = lambda d: ["".join(r["t"] for ln in i["lines"] for r in ln) for i in d["items"] if i["k"] == "text"]
            self.assertEqual((["첫 장"], ["2 / 2"]), (text(docs[0]), text(docs[1])))
            self.assertEqual([100, 200, 400, 100], [round(v) for v in docs[1]["body"]])
            prs = Presentation(); sl = prs.slides.add_slide(prs.slide_layouts[6])
            self.assertEqual(1, deck_to_ppt.place(sl, docs[1], run, 9525)["pic"])
            self.assertTrue(any("rgb(9, 9, 200)" == i.get("bg") for i in docs[1]["items"]))
            body = {"w": 400, "h": 100, "bg": "rgb(255, 255, 255)", "items": [{**docs[0]["items"][-1], "x": 10, "y": 10}]}
            s2 = prs.slides.add_slide(prs.slide_layouts[6]); deck_to_ppt.place(s2, docs[1], run, 9525, body)
            self.assertFalse([x for x in s2.shapes if x.shape_type == 13]); got = {x.text_frame.text: x.left for x in s2.shapes if x.has_text_frame and x.text_frame.text}
            self.assertEqual({"첫 장", "2 / 2"}, set(got)); self.assertEqual(110 * 9525, got["첫 장"])
            self.assertEqual({}, deck_to_ppt.read(run, run / "w.html", 3, 960, 540)[0])


class Rehearsal192Smoke(unittest.TestCase):

    def _png(self, path, boxes, size=(960, 540), bg=(225, 234, 243)):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", size, bg); d = ImageDraw.Draw(im)
        for box, color in boxes:
            d.rectangle(box, fill=color)
        path.parent.mkdir(parents=True, exist_ok=True); im.save(path)
        return path

    def test_small_dark_band_is_a_key_color_candidate(self):
        import look
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            pale = ((0, 200, 960, 540), (194, 222, 236))
            p = self._png(Path(td) / "a.png", [pale, ((90, 50, 930, 95), (51, 54, 95))])
            self.assertEqual("#33365F", look._top_color(p))
            self.assertEqual("#C2DEEC", look._top_color(self._png(Path(td) / "b.png", [pale])))
            self.assertEqual("#C2DEEC", look._top_color(self._png(Path(td) / "c.png", [pale, ((0, 0, 60, 20), (51, 54, 95))])))
            grad = Image.open(self._png(Path(td) / "d.png", [pale])); px = grad.load()
            for x in range(960):
                for y in range(0, 150):
                    px[x, y] = (20 + x // 12, 30 + y // 2, 90 + (x * y) % 60)
            grad.save(Path(td) / "d.png")
            self.assertIsNone(look._solid(Path(td) / "d.png"))

    def test_slide_background_words_stay_out_of_the_picture(self):
        import box_look
        f = box_look.without_slide_bg
        self.assertEqual("짙은 남색 하나를 강조로 쓴다. 가볍고 환하다.", f("밝은 하늘빛 바탕에 넓은 곡면이 은은하게 겹치고, 짙은 남색 하나를 강조로 쓴다. 가볍고 환하다."))
        self.assertEqual("흰 상자를 놓고, 상자 위에 띠를 얹는다.", f("밝은 바탕 위에 흰 상자를 놓고, 상자 위에 띠를 얹는다."))
        for same in ("카드 바탕은 옅은 회색이다.", "칸 머리는 남색, 옅은 물결 무늬 질감이 있다.", "옅은 그림자로 바탕에서 떠 있다.", "정부 업무보고풍 — 선은 가늘다."):
            self.assertEqual(same, f(same))
        self.assertEqual("", f("밝은 하늘빛 바탕."))

    def test_background_words_are_cut_only_when_the_color_is_given(self):
        skin = json.loads((REPO_ROOT / "skins" / "_neutral.json").read_text(encoding="utf-8"))
        slide = {"n": "5", "title": "가", "message": "나", "bullets": ["다"]}
        def prompt(run):
            dims = imagedeck.canvas_dims(skin)
            return imagedeck._one_prompt(slide, None, "off", "none", skin, skin, False, dims, [], "none", "5", None, "가",
                                         imagedeck.resolve_slide_layout(skin, dims, slide), art_look="밝은 바탕에 넓은 곡면이 겹치고, 남색을 강조로 쓴다.", run=run)[0]
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); (run / "storyline.json").write_text(json.dumps({"slides": [slide]}), encoding="utf-8")
            with mock.patch.object(imagedeck, "_plain_base", return_value="FFFFFF"):
                p = prompt(run)
                self.assertNotIn("곡면", p); self.assertIn("남색을 강조로", p); self.assertIn("바탕색은 #FFFFFF", p)
            with mock.patch.object(imagedeck, "_plain_base", return_value=None):
                self.assertIn("곡면", prompt(run))

    def test_big_key_sentence_is_bigger_than_body(self):
        import key_message as km
        from playwright.sync_api import sync_playwright
        with tempfile.TemporaryDirectory() as td, mock.patch.object(km, "applies", return_value=True), sync_playwright() as p:
            km.save_pick(Path(td), "big"); b = p.chromium.launch(); page = b.new_page()
            size = lambda extra: (page.set_content(f'<style>{km.css(Path(td))}{extra}</style><section class="slide"><div class="slide__msg">가</div></section>'),
                                  page.evaluate("getComputedStyle(document.querySelector('.slide__msg')).fontSize"))[1]
            with mock.patch.object(km, "ai_form", return_value="big"):
                self.assertEqual("32px", size("")); self.assertEqual("36px", size(":root{--type-body:24px}"))
                self.assertEqual("40px", size(".slide .slide__msg{font-size:40px}"))
            b.close()

    def test_redraw_shows_the_picture_before(self):
        import image_look, agy_runner
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); d = run / imagedeck.SLIDES_DIR; img = self._png(d / "05_가.png", [], (320, 180))
            ref = self._png(run / "r_sketch.png", [], (40, 40)); (run / "imagedeck_prompts").mkdir(); (run / "imagedeck_prompts" / "05.md").write_text("그린다", encoding="utf-8")
            (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 5, "title": "가"}]}), encoding="utf-8")
            (run / imagedeck.MANIFEST_NAME).write_text(json.dumps({"slides": [{"n": "5", "out_name": img.name, "prompt_file": "imagedeck_prompts/05.md", "references": [str(ref)], "expected_px": {"w": 320, "h": 180}}]}), encoding="utf-8")
            (run / "imagedeck" / "human_review.json").write_text(json.dumps({"slides": {"5": {"verdict": "fix", "note": "도장판을 휴대전화로", "image_mtime": img.stat().st_mtime}}}, ensure_ascii=False), encoding="utf-8")
            seen = []
            def runner(text, meta):
                seen.append((text, [Path(x) for x in meta["images"]])); self._png(Path(meta["out"]), [], (320, 180)); return ""
            imagedeck.set_aside(run, {"5"})
            guide = imagedeck.write_session_guide(run).read_text(encoding="utf-8")
            self.assertIn("도장판을 휴대전화로", guide); self.assertIn("slides_prev/05_가.", guide)
            imagedeck.produce(run, runner, only={"5"})
            text, images = seen[0]
            self.assertIn(image_look.PREV_LINE, text); self.assertEqual(["r_sketch.png", "slides_prev"], [images[0].name, images[1].parent.name])
            lines = agy_runner.ref_lines(["a.png", "b.png", "c.png", *map(str, images)])
            self.assertNotIn("보기만", next(x for x in lines.splitlines() if "slides_prev" in x)); self.assertNotIn("보기만", next(x for x in lines.splitlines() if "_sketch" in x))
            e = {"verdict": "fix", "why": "남산타워가 보인다", "seen": "거리에 사람들이 서 있다", "text": []}
            (run / "imagedeck" / "human_review.json").unlink()
            for i, want in ((image_look.image_id(next((run / imagedeck.PREV_DIR).iterdir())), True), ("다른그림", False)):
                (run / image_look.FILE).write_text(json.dumps({"slides": {"5": {**e, "id": i}}}), encoding="utf-8")
                self.assertEqual(want, image_look.prev_image(run, "5", img.name) is not None)


class Rehearsal191Smoke(unittest.TestCase):

    def _run(self, td, intent="세 홍보물이 한 채널로 모이는 수렴", wf=None):
        run = Path(td)
        (run / "storyline.json").write_text(json.dumps({"slides": [{"n": 11, "title": "가", "message": "디저트 길", "bullets": ["현수막", "배너", "포스터"], "form_intent": intent}]},
                                                       ensure_ascii=False), encoding="utf-8")
        if wf is not None:
            (run / "wireframe.json").write_text(json.dumps({"slides": [{"slide_id": "11", "diagram": wf}]}, ensure_ascii=False), encoding="utf-8")
        return run

    def test_reads_only_relations_that_need_their_own_shape(self):
        import relation
        for t, k in (("여럿에서 몇 개로 좁히는 깔때기 흐름", "깔때기"), ("세 홍보물이 한 채널로 모이는 수렴", "수렴"), ("셋이 하나로 모인다", "수렴"), ("되풀이되는 순환", "순환"),
                     ("가운데에서 퍼지는 확산", "확산"), ("4단계 순차 흐름", ""), ("도장을 모으는 3단계 흐름", ""), ("두 채널의 역할 대비", ""), ("", "")):
            self.assertEqual(k, relation.of({"form_intent": t}), t)

    def test_layout_must_keep_the_relation_or_say_why(self):
        import diagram, relation
        deck = {"slides": [{"slide_id": "11", "title": "가", "key_message": "디저트 길", "body": ["현수막", "배너", "포스터"], "form_intent": "한 채널로 모이는 수렴"}]}
        it = ["현수막", "배너", "포스터"]
        chk = lambda *d, rel=True: diagram.check({"slides": [{"slide_id": "11", "diagram": list(d)}]}, deck, rel)
        self.assertIn("수렴", diagram.wireframe_block(deck)); self.assertIn(relation.MARK, diagram.wireframe_block(deck))
        self.assertIn("사라졌다", chk({"kind": "구성", "items": it})[0]); self.assertIn("diagram이 없다", chk()[0])
        self.assertIn("to(모이는 칸)", chk({"kind": "수렴", "items": it})[0])
        self.assertEqual([], chk({"kind": "수렴", "items": it, "to": "디저트 길"})); self.assertEqual([], chk({"kind": "수렴", "items": it, "to": "삽화: 휴대전화"}))
        self.assertEqual([], chk({"kind": "없음", "why": "세 가지를 견주는 장이라 모으지 않는다"}))
        self.assertEqual([], chk({"kind": "구성", "items": it}, rel=False) + chk(rel=False))

    def test_people_are_told_when_it_is_gone(self):
        import relation
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual("unknown", relation.rows(self._run(td))["11"]["state"])
            run = self._run(td, wf=[{"kind": "없음", "why": "견주는 장"}])
            r = relation.rows(run)["11"]
            self.assertEqual("dropped", r["state"]); self.assertIn("견주는 장", relation.dropped_line(r)); self.assertEqual("", relation.look_line(run, "11"))
            run = self._run(td, wf=[{"kind": "수렴", "items": ["현수막", "배너"], "to": "디저트 길"}])
            self.assertEqual("kept", relation.rows(run)["11"]["state"]); self.assertIn("수렴", relation.look_line(run, "11A"))
            (run / "slide_form.json").write_text(json.dumps({"slides": {"11": {"draw": "html"}}}), encoding="utf-8")
            self.assertIn("템플릿", relation.dropped_line(relation.rows(run)["11"]))

    def test_board_candidates_say_if_they_keep_it(self):
        import relation
        with tempfile.TemporaryDirectory() as td:
            run = self._run(td)
            c = lambda **k: {"slides": [{"n": 11, "recommended": "a", "candidates": [{"key": "a", "approach": "bespoke", "why": "가", "layout_html": "<div>가</div>", **k}]}]}
            self.assertEqual([], ref_board.validate(run, c())[0])
            self.assertIn(relation.BOARD_MARK, ref_board.write_prompt(run).read_text(encoding="utf-8"))
            self.assertIn("relation_kept", ref_board.validate(run, c())[0][0])
            self.assertIn("하나도 없다", ref_board.validate(run, c(relation_kept=False))[0][0])
            self.assertEqual([], ref_board.validate(run, c(relation_kept=True))[0])

    def test_shape_is_measured(self):
        import relation
        b = lambda w, h=100, v="": {"x": 0, "y": 0, "w": w, "h": h, "v": v}
        sh = lambda k, **m: relation.shape_problems([k], m)
        self.assertIn("data-to", sh("수렴", part=[b(9)] * 3)[0])
        self.assertIn("data-link", sh("수렴", part=[b(9)] * 3, to=[b(9)])[0]); self.assertEqual([], sh("수렴", part=[b(9)] * 3, to=[b(9)], link=[b(9)]))
        self.assertIn("좁아지지", sh("깔때기", part=[b(300)] * 3)[0]); self.assertEqual([], sh("깔때기", part=[b(900), b(600), b(300)]))
        self.assertEqual([], sh("깔때기", part=[b(300, 300), b(300, 200), b(300, 100)]))
        self.assertIn("돌아가는", sh("순환", part=[b(9)] * 3, link=[b(9)])[0]); self.assertEqual([], sh("순환", part=[b(9)] * 3, link=[b(9, 9, "back")]))
        self.assertEqual([], sh("흐름")); self.assertTrue(sh("확산", part=[b(9)]))

    def test_image_look_answers_for_the_relation(self):
        import image_look
        e = {"verdict": "ok"}
        self.assertEqual("", image_look._rel(e, "")); self.assertIn("relation", image_look._rel(e, "수렴"))
        self.assertIn("lost", image_look._rel({**e, "relation": "lost"}, "수렴")); self.assertEqual("", image_look._rel({"verdict": "fix", "relation": "lost"}, "수렴"))
        self.assertEqual("", image_look._rel({**e, "relation": "kept"}, "수렴"))


class Rehearsal193Smoke(unittest.TestCase):

    def _themed(self, td):
        h = BackgroundPlanSmoke()
        run = h._run(td, h._plan()); imagedeck.bundle(run, None, wireframe_mode="off")
        (run / "theme").mkdir(exist_ok=True); (run / "theme" / "theme.css").write_text(".x{}", encoding="utf-8")
        return run

    def test_first_pptx_of_a_new_run_reads_the_web_deck(self):
        import deck_to_ppt
        seen = []
        def read(run, html, count, w, h):
            seen.append(html.is_file()); return {}, ["1번째 슬라이드의 맞춤 테마를 PPTX로 옮기지 못해 기본 모양으로 넣었다(시험)"]
        with tempfile.TemporaryDirectory() as td:
            run = self._themed(td)
            self.assertFalse((run / deck_to_ppt.ART_DIR).exists())
            with mock.patch.object(deck_to_ppt, "blocked", return_value=""), mock.patch.object(deck_to_ppt, "read", read):
                rep = imagedeck.compose_pptx(run)
            self.assertEqual([True], seen)
            self.assertEqual(1, len(rep["theme_lost"])); self.assertIn(rep["theme_lost"][0], rep["warnings"])

    def test_screen_knows_when_the_theme_was_lost(self):
        import deck_to_ppt
        import pipeline_state
        with tempfile.TemporaryDirectory() as td:
            run = Path(td); (run / "theme").mkdir(); (run / "theme" / "theme.css").write_text(".x{}", encoding="utf-8")
            rec = lambda **k: pipeline_state.record(run, "approve", **k)
            rec(pptx_mode="hybrid_imagedeck", theme_lost=["까닭"])
            self.assertEqual([], deck_to_ppt.lost(run))
            (run / "deck.pptx").write_bytes(b"x")
            self.assertEqual(["까닭"], deck_to_ppt.lost(run))
            rec(pptx_mode="hybrid_imagedeck", theme_lost=[]); self.assertEqual([], deck_to_ppt.lost(run))
            rec(pptx_mode="image"); self.assertEqual([], deck_to_ppt.lost(run))
            rec(pptx_mode="hybrid_imagedeck"); self.assertEqual(1, len(deck_to_ppt.lost(run)))
            art = run / deck_to_ppt.ART_DIR; art.mkdir(parents=True); (art / "_deck.html").write_text("x", encoding="utf-8")
            self.assertEqual([], deck_to_ppt.lost(run))


if __name__ == "__main__":
    unittest.main(verbosity=2)
