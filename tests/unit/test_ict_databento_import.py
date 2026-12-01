import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest


@pytest.mark.parametrize(
    "mode",
    [
        "accepted",
        "display",
        "wrong_contract",
        "duplicate",
        "source_changed",
        "official",
        "wrong_front",
        "mapping_changed",
    ],
)
def test_databento_continuous_import_preserves_raw_contract_and_scale(
    tmp_path, monkeypatch, capsys, mode
):
    from pa_agent.ict_bot.playbook.replay_source import read_replay_store
    from pa_agent.ict_bot.playbook.runner import main

    open_ms = int(datetime(2025, 3, 17, tzinfo=UTC).timestamp()) * 1000
    plan = {
        "protocol": "ict_databento_volume_front_v1",
        "dataset": "GLBX.MDP3",
        "schema": "ohlcv-1m",
        "delay_ms": 125,
        "timestamps": "unix_ns",
        "prices": "fixed_1e9",
        "markets": {},
    }
    if mode == "display":
        plan.update(timestamps="iso8601", prices="decimal")
    official = mode in ("official", "wrong_front", "mapping_changed")
    if official:
        plan["protocol"] = "ict_databento_verified_front_v2"
    for root, base, price in (("NQ", 10, 20000), ("ES", 20, 6000)):
        rows = [
            (
                f"{open_ms * 1000000},33,1,{base},{price * 10**9},{(price + 1) * 10**9},"
                f"{(price - 1) * 10**9},{price * 10**9 + 250000000},20,{root}.v.0"
            ),
            (
                f"{(open_ms + 86400000) * 1000000},33,1,{base + 1},{(price + 10) * 10**9},"
                f"{(price + 11) * 10**9},{(price + 9) * 10**9},{(price + 10) * 10**9},21,{root}.v.0"
            ),
        ]
        if mode == "duplicate" and root == "ES":
            rows.append(rows[-1])
        if mode == "display":
            for index, line in enumerate(rows):
                columns = line.split(",")
                instant = datetime.fromtimestamp(int(columns[0]) // 10**9, UTC)
                columns[0] = instant.strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
                columns[4:8] = [
                    format(Decimal(value).scaleb(-9).normalize(), "f") for value in columns[4:8]
                ]
                rows[index] = ",".join(columns)
        path = tmp_path / f"{root}.csv"
        header = "ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume"
        if official:
            rows = [line.rsplit(",", 1)[0] for line in rows]
        else:
            header += ",symbol"
        path.write_text(
            header + "\n" + "\n".join(rows) + "\n",
            encoding="utf8",
        )
        plan["markets"][f"CME:{root}"] = {
            "files": [{"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
            "contracts": {
                str(base): [{"d0": "2025-03-17", "d1": "2025-03-18", "s": f"{root}H5"}],
                str(base + 1): [{"d0": "2025-03-18", "d1": "2025-03-19", "s": f"{root}M5"}],
            },
        }
        if official:
            leg = plan["markets"][f"CME:{root}"]
            raw = leg.pop("contracts")
            alias = f"{root}.v.0"
            selection = [window[0] | {"s": instrument} for instrument, window in raw.items()]
            if mode == "wrong_front" and root == "ES":
                selection[-1] = selection[-1] | {"s": str(base)}

            def mapping(destination, stype_in, stype_out, mappings):
                payload = {
                    "result": mappings,
                    "symbols": list(mappings),
                    "status": 0,
                    "start_date": "2025-03-17",
                    "end_date": "2025-03-19",
                    "partial": [],
                    "not_found": [],
                    "message": "OK",
                    "stype_in": stype_in,
                    "stype_out": stype_out,
                }
                destination.write_text(json.dumps(payload), encoding="utf8")
                return {
                    "path": destination.name,
                    "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                }

            leg["raw_mapping"] = mapping(
                tmp_path / f"{root}.raw.json", "instrument_id", "raw_symbol", raw
            )
            leg["files"][0]["continuous_mapping"] = mapping(
                tmp_path / f"{root}.symbology.json",
                "continuous",
                "instrument_id",
                {alias: selection},
            )
    if mode == "wrong_contract":
        plan["markets"]["CME:ES"]["contracts"]["21"][0]["s"] = "ES.v.0"
    if mode == "source_changed":
        plan["markets"]["CME:ES"]["files"][0]["sha256"] = "0" * 64
    if mode == "mapping_changed":
        plan["markets"]["CME:ES"]["raw_mapping"]["sha256"] = "0" * 64
    profile, database = tmp_path / "source.json", tmp_path / "cme.sqlite"
    profile.write_text(json.dumps(plan), encoding="utf8")
    monkeypatch.setattr("sys.argv", ["playbook", "load-databento", str(database), str(profile)])
    if mode not in ("accepted", "display", "official"):
        with pytest.raises(ValueError, match=r"contract|duplicate|SHA256|front"):
            main()
        assert not database.exists()
        assert not list(tmp_path.glob(".ict-cme-*.sqlite"))
        return
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["protocol"] == plan["protocol"]
    fingerprint, rows = read_replay_store(database, latest=open_ms + 2 * 86400000)
    assert report["data_sha256"] == fingerprint and len(rows) == 4
    assert [row.contract for row in rows] == ["ESH5", "ESM5", "NQH5", "NQM5"]
    assert str(rows[0].c) == "6000.25" and rows[0].known == open_ms + 60125
    assert report["markets"]["CME:ES"]["contracts"] == ["ESH5", "ESM5"]
    assert report["markets"]["CME:ES"]["rolls"] == [
        {"start": open_ms + 86400000, "previous": "ESH5", "contract": "ESM5"}
    ]
    assert report["unpaired_minutes"] == {"CME:ES": 0, "CME:NQ": 0}
    before = database.read_bytes()
    with pytest.raises(FileExistsError):
        main()
    assert database.read_bytes() == before
