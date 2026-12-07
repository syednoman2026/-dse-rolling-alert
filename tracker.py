import os
import time
import requests
import pandas as pd
from bs4 import BeautifulSoup
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

BD_TZ = timezone(timedelta(hours=6))
NOW = datetime.now(BD_TZ)
DATE_STR = NOW.strftime("%d/%m/%y")
DATE_OBJ = NOW.strftime("%Y-%m-%d")

HISTORY_FILE = "history.csv"
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

def send_telegram(message):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    u1 = "https://api."
    u2 = "telegram.org/bot"
    url = u1 + u2 + TELEGRAM_TOKEN + "/sendMessage"
    for i in range(0, len(message), 4000):
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message[i:i+4000]}, timeout=15)

def parse_html_tables(html_content):
    soup = BeautifulSoup(html_content, "html.parser")
    tables = soup.find_all("table")
    records = []
    for table in tables:
        rows = table.find_all("tr")
        if len(rows) < 10:
            continue
        # হেডার থেকে কলামের অবস্থান (LTP, CloseP, %Change) খুঁজে বের করা
        headers = [th.text.strip().upper() for th in rows[0].find_all(["th", "td"])]
        idx_code, idx_ltp, idx_close, idx_chg, idx_ycp = -1, -1, -1, -1, -1
        for i, h in enumerate(headers):
            if "CODE" in h or "SYMBOL" in h:
                idx_code = i
            elif "LTP" in h or "LAST" in h:
                idx_ltp = i
            elif "CLOSE" in h or "CLOSP" in h:
                idx_close = i
            elif "%" in h or "CHG" in h or "CHANGE" in h:
                if idx_chg == -1:
                    idx_chg = i
            elif "YCP" in h:
                idx_ycp = i

        # যদি হেডার স্পষ্ট না হয়, তবে DSE-এর স্ট্যান্ডার্ড কলাম ক্রম ধরা হবে
        if idx_code == -1 and len(headers) >= 7:
            idx_code, idx_ltp, idx_close, idx_ycp = 1, 2, 5, 6

        if idx_code != -1 and idx_ltp != -1 and idx_close != -1:
            for r in rows[1:]:
                cols = [c.text.strip().replace(",", "").replace("%", "") for c in r.find_all("td")]
                if len(cols) > max(idx_code, idx_ltp, idx_close):
                    try:
                        tcode = cols[idx_code].strip()
                        ltp = float(cols[idx_ltp])
                        closep = float(cols[idx_close])
                        if idx_chg != -1 and idx_chg < len(cols) and cols[idx_chg] not in ["", "-", "--"]:
                            pct = float(cols[idx_chg])
                        elif idx_ycp != -1 and idx_ycp < len(cols) and float(cols[idx_ycp]) > 0:
                            ycp = float(cols[idx_ycp])
                            pct = ((closep - ycp) / ycp) * 100
                        else:
                            pct = 0.0

                        if closep > ltp and ltp > 0 and len(tcode) >= 2:
                            records.append({
                                "Date_Obj": DATE_OBJ,
                                "D/M/Y": DATE_STR,
                                "Tcode": tcode,
                                "LTP": ltp,
                                "ClosP": closep,
                                "%Chg": round(pct, 2)
                            })
                    except ValueError:
                        continue
        if records:
            return pd.DataFrame(records)
    return None

def fetch_with_browser():
    # সোর্স তালিকা: প্রথমে DSE নিউ সাইট, তারপর ওল্ড সাইট
    urls = [
        "https://www." + "dse.com.bd/markets/latest-share-price",
        "https://www." + "dse.com.bd/latest_share_price_scroll_l.php",
        "https://old." + "dse.com.bd/latest_share_price_scroll_l.php"
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        for url in urls:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(8000) # জাভাস্ক্রিপ্ট টেবিল লোড হওয়ার জন্য ৮ সেকেন্ড অপেক্ষা
                html = page.content()
                df = parse_html_tables(html)
                if df is not None and not df.empty:
                    browser.close()
                    return df
            except Exception as e:
                print(f"Browser error on {url}: {e}")
        browser.close()
    return None

def main():
    df_today = fetch_with_browser()
    if df_today is None or df_today.empty:
        send_telegram(f"⚠️ {DATE_STR} MISS")
        return

    # ডুপ্লিকেট বাদ দিয়ে %Chg অনুযায়ী সাজানো
    df_today = df_today.drop_duplicates(subset=["Tcode"]).sort_values(by="%Chg", ascending=False).reset_index(drop=True)

    if os.path.exists(HISTORY_FILE):
        df_hist = pd.read_csv(HISTORY_FILE)
        df_hist = df_hist[df_hist["Date_Obj"] != DATE_OBJ]
        df_all = pd.concat([df_hist, df_today], ignore_index=True)
    else:
        df_all = df_today.copy()

    df_all.to_csv(HISTORY_FILE, index=False)

    df_all["Date_Obj"] = pd.to_datetime(df_all["Date_Obj"])
    today_dt = pd.to_datetime(DATE_OBJ)
    d_1w = today_dt - timedelta(days=7)
    d_2w = today_dt - timedelta(days=14)
    d_1m = today_dt - timedelta(days=30)

    lines = [f"📊 DSE ClosP > LTP ({DATE_STR})\n# | Tcode | LTP | ClosP | %Chg | 1W | 2W | 1M"]
    for idx, row in df_today.iterrows():
        tc = row["Tcode"]
        st_hist = df_all[df_all["Tcode"] == tc]
        c_1w = len(st_hist[st_hist["Date_Obj"] >= d_1w])
        c_2w = len(st_hist[st_hist["Date_Obj"] >= d_2w])
        c_1m = len(st_hist[st_hist["Date_Obj"] >= d_1m])
        chg = row["%Chg"]
        status = f"+{chg}% (Gain)" if chg > 0 else (f"{chg}% (Decl)" if chg < 0 else "0.0% (Unch)")
        new_tag = " [NEW]" if c_1m == 1 else ""
        lines.append(f"{idx+1}. {tc} | {row['LTP']} | {row['ClosP']} | {status} | {c_1w} | {c_2w} | {c_1m}{new_tag}")

    send_telegram("\n".join(lines))

if __name__ == "__main__":
    main()
