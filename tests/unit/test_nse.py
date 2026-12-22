"""The file layouts are NSE's. The prices are SYNTHETIC. The Bosch action is the
one NSE lists for 23 December 2026."""
import json
import zipfile
from datetime import date, timedelta

import pytest
from conftest import COMPANIES, INTAKE, ist

from sutra.clean.companies import load_companies
from sutra.clean.market import history, members
from sutra.config import load_intake
from sutra.connectors.nse import BadFile, NseIntake, read_action
from sutra.connectors.text import FeedOff

HEAD = ("TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,OpnPric,"
        "HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal\n")
SRF, MARUTI = "INE647A01010", "INE585B01010"
EVENING = ist(2026, 12, 22, 20, 0)


def bhavcopy(folder, day, *rows, name=None):
    """rows: (isin, symbol, close[, series, volume, value])."""
    text = HEAD
    for isin, symbol, close, *rest in rows:
        series, volume, value = (*rest, *("EQ", 1000, close * 1000)[len(rest):])
        text += (f"{day},{day},CM,NSE,STK,1,{isin},{symbol},{series},,{close},{close + 1},"
                 f"{close - 1},{close},{close},{close},{volume},{value}\n")
    path = folder / (name or f"BhavCopy_NSE_CM_0_0_0_{day.replace('-', '')}_F_0000.csv")
    path.write_text(text)
    return path


def actions(folder, *rows, name="CF-CA-equities.csv"):
    text = '"SYMBOL","COMPANY NAME","SERIES","PURPOSE","FACE VALUE","EX-DATE","RECORD DATE"\n'
    text += "".join(f'"{s}","X","EQ","{p}","10","{d}","{d}"\n' for s, p, d in rows)
    (folder / name).write_text(text)
    return folder / name


@pytest.fixture
def nse(db, intake):
    load_companies(db, COMPANIES, now=lambda: ist(2026, 1, 1))
    return NseIntake(db, intake, now=lambda: EVENING)


def closes(db, company, as_of=EVENING):
    return [(str(d["day"]), d["close"], round(d["adj_close"], 6)) for d in history(db, company, as_of)]


# ---------- reading ----------
def test_EXT_3_nse_is_off_until_the_licence_is_noted(db, tmp_path):
    bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100))
    with pytest.raises(FeedOff, match="nse"):
        NseIntake(db, load_intake(INTAKE)).add_folder(tmp_path)


def test_three_layouts_give_the_same_prices(nse, db, tmp_path):
    first = nse.add_file(bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100)))
    assert (first["new"], first["unknown"]) == (1, 0)
    # The older file: no ISIN, a space after each comma, value in lakh.
    full = tmp_path / "sec_bhavdata_full_22122026.csv"
    full.write_text("SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, "
                    "CLOSE_PRICE, AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, "
                    "DELIV_PER\nSRF, EQ, 22-Dec-2026, 99, 100, 101, 99, 100, 100, 100, 1000, 1.00, 5, "
                    "-, -\n")
    assert nse.add_file(full)["same"] == 1
    zipped = tmp_path / "copy.csv.zip"
    with zipfile.ZipFile(zipped, "w") as archive:
        archive.write(bhavcopy(tmp_path, "2026-12-21", (SRF, "SRF", 90)), "inside.csv")
    assert nse.add_file(zipped)["new"] == 1
    assert [c[1] for c in closes(db, "company:srf")] == [90, 100]


def test_the_date_comes_from_inside_the_file(nse, db, tmp_path):
    """On a holiday the exchange has been seen to serve the last session again."""
    nse.add_file(bhavcopy(tmp_path, "2026-12-21", (SRF, "SRF", 90)))
    holiday = bhavcopy(tmp_path, "2026-12-21", (SRF, "SRF", 90), (MARUTI, "MARUTI", 50),
                       name="BhavCopy_NSE_CM_0_0_0_20261222_F_0000.csv")
    count = nse.add_file(holiday)
    assert (count["same"], count["new"]) == (1, 1)
    assert {str(r["day"]) for r in db.query("SELECT day FROM price_day")} == {"2026-12-21"}


def test_bonds_and_strangers_are_not_stored(nse, db, tmp_path):
    count = nse.add_file(bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100),
                                  ("IN0020460001", "706GS2046", 100, "GS"),
                                  ("INE000X01014", "NOBODY", 5)))
    assert (count["new"], count["not_shares"], count["unknown"]) == (1, 1, 1)


def test_NSEs_list_of_securities_makes_the_rest_known(nse, db, tmp_path):
    (tmp_path / "EQUITY_L.csv").write_text(
        "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, "
        "FACE VALUE\nSRF,SRF Limited,EQ,18-AUG-2003,10,1,INE647A01010,10\n"
        "NOBODY,Nobody Limited,EQ,04-JAN-2010,10,1,INE000X01014,10\n")
    bhavcopy(tmp_path, "2026-12-22", ("INE000X01014", "NOBODY", 5))
    done = nse.add_folder(tmp_path)
    assert dict(done["EQUITY_L.csv"]) == {"rows": 2, "new": 1, "unknown": 0, "same": 1}
    assert done["BhavCopy_NSE_CM_0_0_0_20261222_F_0000.csv"]["new"] == 1


def test_bad_files_and_rows_do_not_stop_the_rest(nse, db, tmp_path):
    (tmp_path / "strange.csv").write_text("a,b\n1,2\n")
    path = bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100), (MARUTI, "MARUTI", 50))
    path.write_text(path.read_text().replace(",49,50,50,", ",60,50,50,"))     # low above close
    done = nse.add_folder(tmp_path)
    assert "not a known NSE file" in done["strange.csv"]
    assert (done[path.name]["new"], done[path.name]["refused"]) == (1, 1)
    with pytest.raises(BadFile, match="future"):
        nse.add_file(bhavcopy(tmp_path, "2026-12-24", (SRF, "SRF", 100)))


# ---------- corporate actions ----------
@pytest.mark.parametrize("purpose, kind, factor, cash", [
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share", "split", .2, 0),
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share", "split", .1, 0),
    ("Bonus 3:1", "bonus", .25, 0), ("Bonus issue 1:2", "bonus", 2 / 3, 0),
    ("Dividend - Re 0.90 Per Share", "dividend", 1, .9),
    ("Interim Dividend - Rs 5 Per Share Special Dividend - Rs 10.50 Per Share", "dividend", 1, 15.5),
    ("Consolidation of Shares From Re 1 To Rs 10", "split", 10, 0),
    ("Bonus Non-Convertible Preference Shares 4:1", "other", 1, 0),     # no new equity shares
    ("Rights 1:5 @ Premium Rs 90/-", "other", 1, 0), ("Demerger", "other", 1, 0)])
def test_what_an_action_does_to_one_share(purpose, kind, factor, cash):
    action = read_action(purpose)
    assert (action.kind, action.cash_inr) == (kind, pytest.approx(cash))
    assert action.share_factor == pytest.approx(factor)


def test_a_split_and_a_bonus_on_one_day(nse, db, tmp_path):
    """Bosch, 23 December 2026: Rs 10 to Rs 2, and 3:1. One share becomes 20, and
    a split gives the share a new ISIN."""
    nse.add_file(bhavcopy(tmp_path, "2026-12-18", (SRF, "SRF", 40000)))
    nse.add_file(bhavcopy(tmp_path, "2026-12-21", ("INE647A01028", "SRF", 2040)))
    nse.add_file(actions(tmp_path, ("SRF", "Face Value Split (Sub-Division) - From Rs 10/- Per Share To "
                                    "Rs 2/- Per Share", "21-Dec-2026"), ("SRF", "Bonus 3:1", "21-Dec-2026")))
    assert closes(db, "company:srf") == [("2026-12-18", 40000, 2000), ("2026-12-21", 2040, 2040)]
    days = history(db, "company:srf", EVENING)
    assert days[1]["change"] == pytest.approx(.02)
    assert days[0]["adj_volume"] == 20 * days[0]["volume"]


def test_a_dividend_is_part_of_the_return(nse, db, tmp_path):
    nse.add_file(bhavcopy(tmp_path, "2026-12-18", (SRF, "SRF", 100)))
    nse.add_file(bhavcopy(tmp_path, "2026-12-21", (SRF, "SRF", 96)))
    nse.add_file(actions(tmp_path, ("SRF", "Dividend - Rs 4 Per Share", "21-Dec-2026")))
    assert history(db, "company:srf", EVENING)[1]["change"] == pytest.approx(0)


# ---------- point in time ----------
def test_ARC_1_prices_are_seen_only_once_known(nse, db, tmp_path):
    nse.add_file(bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100)))
    assert closes(db, "company:srf", EVENING - timedelta(seconds=1)) == []
    assert len(closes(db, "company:srf", EVENING)) == 1


def test_old_prices_are_not_known_at_that_days_cutoff(db, intake, tmp_path):
    """The run freezes at 15:45. The day's close is published in the evening."""
    load_companies(db, COMPANIES, now=lambda: ist(2026, 1, 1))
    NseIntake(db, intake, now=lambda: EVENING).add_file(
        bhavcopy(tmp_path, "2026-12-01", (SRF, "SRF", 100)), backfill=True)
    assert closes(db, "company:srf", ist(2026, 12, 1, 15, 45)) == []
    assert len(closes(db, "company:srf", ist(2026, 12, 2, 15, 45))) == 1


def test_a_corrected_price_keeps_the_first_one(nse, db, intake, tmp_path):
    nse.add_file(bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 100)))
    later = NseIntake(db, intake, now=lambda: EVENING + timedelta(hours=1))
    assert later.add_file(bhavcopy(tmp_path, "2026-12-22", (SRF, "SRF", 101)))["corrected"] == 1
    assert closes(db, "company:srf", EVENING)[0][1] == 100
    assert closes(db, "company:srf", EVENING + timedelta(hours=1))[0][1] == 101


def test_a_correction_found_in_old_data_is_dated_when_found(db, intake, tmp_path):
    load_companies(db, COMPANIES, now=lambda: ist(2026, 1, 1))
    nse = NseIntake(db, intake, now=lambda: EVENING)
    nse.add_file(bhavcopy(tmp_path, "2026-12-01", (SRF, "SRF", 100)), backfill=True)
    nse.add_file(bhavcopy(tmp_path, "2026-12-01", (SRF, "SRF", 101)), backfill=True)
    assert closes(db, "company:srf", ist(2026, 12, 5))[0][1] == 100
    assert closes(db, "company:srf", EVENING)[0][1] == 101


def test_an_action_announced_later_does_not_change_an_earlier_view(nse, db, intake, tmp_path):
    for day, close in (("2026-12-18", 100), ("2026-12-21", 50)):
        nse.add_file(bhavcopy(tmp_path, day, (SRF, "SRF", close)))
    later = NseIntake(db, intake, now=lambda: EVENING + timedelta(hours=1))
    later.add_file(actions(tmp_path, ("SRF", "Bonus 1:1", "21-Dec-2026")))
    assert closes(db, "company:srf", EVENING)[0][2] == 100
    assert closes(db, "company:srf", EVENING + timedelta(hours=1))[0][2] == 50


def test_index_members_are_those_of_the_day(db, intake, tmp_path):
    """A company that left the index later is still there for older dates."""
    load_companies(db, COMPANIES, now=lambda: ist(2026, 1, 1))
    head = "Company Name,Industry,Symbol,Series,ISIN Code\n"
    for day, rows in (("20260930", [SRF, MARUTI]), ("20261221", [MARUTI])):
        path = tmp_path / f"ind_nifty500list_{day}.csv"
        path.write_text(head + "".join(f"X,Y,{i[:5]},EQ,{i}\n" for i in rows))
        NseIntake(db, intake, now=lambda: EVENING).add_file(path, backfill=True)
    assert members(db, "nifty500", ist(2026, 10, 15)) == [MARUTI, SRF]
    assert members(db, "nifty500", EVENING) == [MARUTI]
    assert members(db, "nifty500", ist(2026, 9, 1)) == []


def test_the_json_form_of_actions_is_read_too(nse, db, tmp_path):
    (tmp_path / "a.json").write_text(json.dumps([{
        "symbol": "SRF", "comp": "SRF Limited", "isin": SRF, "series": "EQ", "faceVal": "10",
        "subject": "Bonus 1:1", "exDate": "21-Dec-2026", "recDate": "21-Dec-2026"}]))
    assert nse.add_file(tmp_path / "a.json")["new"] == 1
    assert db.query("SELECT ex_date FROM corporate_action")[0]["ex_date"] == date(2026, 12, 21)
