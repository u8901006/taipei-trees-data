from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

import scripts.fetch_schedule as fetcher

from scripts.parse_pruning_schedule import (
    ScheduleParseError,
    build_schedule_document,
    discover_schedule_urls,
    parse_schedule,
)


FIXTURES = Path(__file__).parent / "fixtures"
BASE_URL = "https://pkl.gov.taipei/News.aspx?n=EBBD7C86561BDECF&sms=6C795C257A5AC781"
RETRIEVED_AT = datetime(2026, 8, 1, 0, 0, tzinfo=UTC)


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_discovers_current_street_and_park_schedule_urls() -> None:
    urls = discover_schedule_urls(fixture("pruning_index.html"), BASE_URL)

    assert urls == {
        "street": "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=STREET",
        "park": "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=PARK",
    }


def test_official_index_without_street_schedule_reports_partial_sources() -> None:
    urls = discover_schedule_urls(fixture("pruning_index_missing_street.html"), BASE_URL)

    assert urls["street"] is None
    assert urls["park"] == (
        "https://pkl.gov.taipei/News_Content.aspx?n=EBBD7C86561BDECF"
        "&s=090388931538654E&sms=6C795C257A5AC781"
    )


def test_official_index_without_park_schedule_reports_partial_sources() -> None:
    urls = discover_schedule_urls(fixture("pruning_index_missing_park.html"), BASE_URL)

    assert urls["park"] is None
    assert urls["street"] == (
        "https://pkl.gov.taipei/News_Content.aspx?n=EBBD7C86561BDECF"
        "&s=90AAB30E74583989&sms=6C795C257A5AC781"
    )


@pytest.mark.parametrize("category", ["street", "park"])
def test_discovery_rejects_ambiguous_category(category: str) -> None:
    labels = {"street": "行道樹預定修剪行程", "park": "公園樹木預定修剪行程"}
    other = "park" if category == "street" else "street"

    def anchor(kind: str) -> str:
        return f'<a href="/{kind}">{labels[kind]}</a>'

    with pytest.raises(ScheduleParseError) as caught:
        discover_schedule_urls((anchor(other) + anchor(category) * 2).encode(), BASE_URL)

    assert caught.value.code == f"index_ambiguous_{category}"


@pytest.mark.parametrize("missing", ["street", "park"])
@pytest.mark.parametrize("watering_count", [0, 2])
def test_missing_category_without_unique_watering_marker_fails_closed(
    missing: str, watering_count: int
) -> None:
    remaining = (
        '<a href="/park">公園樹木預定修剪行程</a>'
        if missing == "street"
        else '<a href="/street">行道樹預定修剪行程</a>'
    )
    watering = '<a href="/watering">公園處預定澆灌一覽表</a>'
    with pytest.raises(ScheduleParseError) as caught:
        discover_schedule_urls((remaining + watering * watering_count).encode(), BASE_URL)

    expected = (
        "index_ambiguous_watering" if watering_count else f"index_unconfirmed_missing_{missing}"
    )
    assert caught.value.code == expected


def test_watering_without_any_pruning_schedule_fails_closed() -> None:
    with pytest.raises(ScheduleParseError) as caught:
        discover_schedule_urls('<a href="/watering">公園處預定澆灌一覽表</a>'.encode(), BASE_URL)
    assert caught.value.code == "index_missing_schedules"


def test_partial_index_rejects_nonofficial_watering_link() -> None:
    html = (
        '<a href="/street">行道樹預定修剪行程</a>'
        '<a href="https://example.com/watering">公園處預定澆灌一覽表</a>'
    )
    with pytest.raises(ScheduleParseError):
        discover_schedule_urls(html.encode(), BASE_URL)


def test_parse_street_schedule_preserves_official_evidence_without_inferring_name() -> None:
    source_url = "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=STREET"

    schedules = parse_schedule(fixture("pruning_street.html"), "street", source_url, RETRIEVED_AT)

    assert schedules[0] == {
        "schedule_id": schedules[0]["schedule_id"],
        "category": "street",
        "start_date": "2026-07-28",
        "end_date": "2026-07-29",
        "districts": [],
        "locations": ["民生東路四段"],
        "team": "園藝一隊",
        "work_type": "修剪",
        "work_detail": "喬木修剪",
        "planned_count": 152,
        "work_unit": "海棠園藝有限公司",
        "basis": "里長建議",
        "requester_type": "village_chief_recommendation",
        "requester_name": None,
        "source_url": source_url,
        "published_at": None,
        "retrieved_at": RETRIEVED_AT.isoformat(),
    }
    assert schedules[1]["locations"] == ["瑞光路", "潭美街"]
    assert schedules[1]["planned_count"] == 12
    assert schedules[1]["requester_type"] == "councillor_case"
    assert schedules[1]["requester_name"] is None
    assert len(schedules) == 2


def test_parse_park_schedule_uses_district_park_and_responsible_unit() -> None:
    source_url = "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=PARK"

    schedules = parse_schedule(fixture("pruning_park.html"), "park", source_url, RETRIEVED_AT)

    assert schedules[0]["category"] == "park"
    assert schedules[0]["start_date"] == schedules[0]["end_date"] == "2026-07-31"
    assert schedules[0]["districts"] == ["大安區"]
    assert schedules[0]["locations"] == ["大安森林公園"]
    assert schedules[0]["work_unit"] == "青年公園管理所"
    assert schedules[0]["basis"] is None
    assert schedules[0]["requester_name"] is None
    assert schedules[1]["start_date"] == "2026-08-01"
    assert schedules[1]["districts"] == ["萬華區"]
    assert schedules[1]["work_unit"] == "青年公園管理所"


def range_table(team_header: str, team: str, location: str) -> bytes:
    # Column order and labels from the official November 30 update.
    headers = [
        "作業期間(起)",
        "作業期間(迄)",
        team_header,
        "地點",
        "施工項目",
        "施工內容",
        "數量",
        "施作單位",
    ]
    values = [
        "2026/11/30",
        "2026/12/11",
        team,
        location,
        "計畫性修剪",
        "全樹型修剪",
        "8",
        "示例廠商",
    ]
    header = "".join(f"<th>{value}</th>" for value in headers)
    row = "".join(f"<td>{value}</td>" for value in values)
    return f"<table><tr>{header}</tr><tr>{row}</tr></table>".encode()


def test_parse_current_street_range_without_basis() -> None:
    schedules = parse_schedule(
        range_table("分隊", "園藝工程隊(東區分隊)", "新東街"),
        "street",
        "https://pkl.gov.taipei/street",
        RETRIEVED_AT,
    )

    assert len(schedules) == 1
    schedule = schedules[0]
    assert schedule["start_date"] == "2026-11-30"
    assert schedule["end_date"] == "2026-12-11"
    assert schedule["locations"] == ["新東街"]
    assert schedule["basis"] is None
    assert schedule["requester_type"] is None
    assert schedule["requester_name"] is None


def test_parse_december_short_street_table_preserves_all_four_rows() -> None:
    schedules = parse_schedule(
        fixture("pruning_street_short.html"),
        "street",
        "https://pkl.gov.taipei/street",
        RETRIEVED_AT,
    )

    assert len(schedules) == 4
    assert [item["planned_count"] for item in schedules] == [108, 36, 139, 166]
    assert schedules[0]["end_date"] == "2027-01-01"
    assert schedules[1]["locations"] == ["基隆路三段"]
    assert schedules[2]["locations"] == ["士東路"]
    assert schedules[3]["locations"] == ["249號綠地", "250號綠地"]
    assert all(item["work_type"] is None and item["basis"] is None for item in schedules)
    assert all(
        item["districts"] == [] and item["work_detail"] == "全樹型修剪" for item in schedules
    )
    assert all(item["requester_name"] is None for item in schedules)
    assert all(item["work_unit"] for item in schedules)


def test_short_street_schema_does_not_relax_park_schema() -> None:
    short_park = (
        fixture("pruning_street_short.html").decode().replace("<th>分隊</th>", "<th>單位</th>")
    )
    with pytest.raises(ScheduleParseError):
        parse_schedule(short_park.encode(), "park", "https://pkl.gov.taipei/park", RETRIEVED_AT)


def test_parse_current_park_range_without_inventing_district() -> None:
    schedules = parse_schedule(
        range_table("單位", "花卉中心內湖分隊", "文德3號、明美公園"),
        "park",
        "https://pkl.gov.taipei/park",
        RETRIEVED_AT,
    )

    assert len(schedules) == 1
    schedule = schedules[0]
    assert schedule["category"] == "park"
    assert schedule["start_date"] == "2026-11-30"
    assert schedule["end_date"] == "2026-12-11"
    assert schedule["districts"] == []
    assert schedule["locations"] == ["文德3號", "明美公園"]
    assert schedule["team"] == "花卉中心內湖分隊"
    assert schedule["work_type"] == "計畫性修剪"
    assert schedule["work_detail"] == "全樹型修剪"
    assert schedule["planned_count"] == 8
    assert schedule["work_unit"] == "示例廠商"


def test_build_document_is_stably_sorted_and_versioned() -> None:
    street = parse_schedule(
        fixture("pruning_street.html"), "street", "https://pkl.gov.taipei/street", RETRIEVED_AT
    )
    park = parse_schedule(
        fixture("pruning_park.html"), "park", "https://pkl.gov.taipei/park", RETRIEVED_AT
    )

    document = build_schedule_document([*street, *park], RETRIEVED_AT)

    assert document["schema_version"] == 1
    assert document["retrieved_at"] == RETRIEVED_AT.isoformat()
    assert document["source_status"] == {"street": "available", "park": "available"}
    assert document["schedules"] == sorted(
        document["schedules"], key=lambda item: (item["start_date"], item["schedule_id"])
    )


def test_missing_required_headers_fail_closed() -> None:
    with pytest.raises(ScheduleParseError, match="schedule parse failed"):
        parse_schedule(
            "<table><tr><th>地點</th></tr><tr><td>仁愛路</td></tr></table>".encode(),
            "street",
            "https://pkl.gov.taipei/street",
            RETRIEVED_AT,
        )


@pytest.mark.parametrize("current_layout", [False, True])
def test_fetch_bundle_archives_evidence_and_atomically_writes_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, current_layout: bool
) -> None:
    street_url = "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=STREET"
    park_url = "https://pkl.gov.taipei/News_Content.aspx?n=LIST&s=PARK"
    content = {
        BASE_URL: fixture("pruning_index.html"),
        street_url: (
            range_table("分隊", "園藝工程隊", "新東街")
            if current_layout
            else fixture("pruning_street.html")
        ),
        park_url: (
            range_table("單位", "公園管理所", "明美公園")
            if current_layout
            else fixture("pruning_park.html")
        ),
    }

    def fake_download(url: str, _client: object, _sleeper: object) -> tuple[str, str, bytes]:
        return url, "text/html", content[url]

    monkeypatch.setattr(fetcher, "_download", fake_download)
    processed = tmp_path / "processed" / "pruning_schedule.json"

    result = fetcher.fetch_schedule_bundle(
        BASE_URL,
        tmp_path / "raw",
        processed,
        object(),
        clock=lambda: RETRIEVED_AT,
        sleeper=lambda _delay: None,
    )

    expected_count = 2 if current_layout else 4
    assert result.schedule_count == expected_count
    assert result.new_files == 3
    assert len(result.paths) == 3
    assert all(path.exists() for path in result.paths)
    document = __import__("json").loads(processed.read_text(encoding="utf-8"))
    assert document["schema_version"] == 1
    assert document["source_status"] == {"street": "available", "park": "available"}
    assert len(document["schedules"]) == expected_count


def test_fetch_bundle_does_not_replace_last_valid_document_on_parse_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    processed = tmp_path / "processed" / "pruning_schedule.json"
    processed.parent.mkdir(parents=True)
    processed.write_text('{"last":"valid"}\n', encoding="utf-8")

    def fake_download(url: str, _client: object, _sleeper: object) -> tuple[str, str, bytes]:
        if url == BASE_URL:
            return url, "text/html", fixture("pruning_index.html")
        return url, "text/html", b"<html><table><tr><th>broken</th></tr></table></html>"

    monkeypatch.setattr(fetcher, "_download", fake_download)

    with pytest.raises(ScheduleParseError):
        fetcher.fetch_schedule_bundle(
            BASE_URL,
            tmp_path / "raw",
            processed,
            object(),
            clock=lambda: RETRIEVED_AT,
            sleeper=lambda _delay: None,
        )

    assert processed.read_text(encoding="utf-8") == '{"last":"valid"}\n'


def test_document_rejects_both_categories_not_listed() -> None:
    with pytest.raises(ScheduleParseError):
        build_schedule_document([], RETRIEVED_AT, {"street": "not_listed", "park": "not_listed"})
