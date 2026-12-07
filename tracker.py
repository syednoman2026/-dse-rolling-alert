import os
import requests
from bs4 import BeautifulSoup
import pandas as pd
from datetime import datetime, timedelta, timezone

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

def fetch_dse_sources():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json, text/html, */*"
    }
    records = []

    # সোর্স ১: AmarStock (যেখানে কলাম ০=Code, ১=LTP, ২=%, ৬=Close, ৭=YCP)
    try:
        am_url = "https://www." + "amarstock.com/latest-share-price"
        res = requests.get(am_url, headers=headers, timeout=20)
        if res.status_code == 200:
            soup = BeautifulSoup(res.text, "html.parser")
            table = soup.find("table")
            if table:
                for r in table.find_all("tr")[1:]:
                    cols = [c.text.strip().replace(",", "") for c in r.find_all("td")]
                    if len(cols) >= 8:
                        try:
                            tcode = cols[0]
                            ltp = float(cols[1])
                            pct = float(cols[2])
                            closep = float(cols[6])
                            if closep > ltp and ltp > 0 and tcode.isalpha():
                                records.append({
                                    "Date_Obj": DATE_OBJ, "D/M/Y": DATE_STR,
                                    "Tcode": tcode, "LTP": ltp, "ClosP": closep, "%Chg": round(pct, 2)
                                })
                        except ValueError:
                            continue
        if records:
            return pd.DataFrame(records)
    except Exception as e:
        print("AmarStock err:", e)

    # সোর্স ২: DSE Old/Backup Scroll Page
    for sub in ["www.", "old."]:
        try:
            dse_url = f"https://{sub}dse.com.bd/latest_share_price_scroll_l.php"
            res = requests.get(dse_url, headers=headers, timeout=20)
            if res.status_code == 200:
                soup = BeautifulSoup(res.text, "html.parser")
                table = soup.find("table")
                if table:
                    for r in table.find_all("tr")[1:]:
                        cols = [c.text.strip().replace(",", "") for c in r.find_all("td")]
                        if len(cols) >= 7:
                            try:
                                tcode = cols[1]
                                ltp = float(cols[2])
                                closep = float(cols[5])
                                ycp = float(cols[6])
                                if closep > ltp and ltp > 0:
                                    pct = round(((closep - ycp) / ycp * 100), 2) if ycp > 0 else 0.0
                                    records.append({
                                        "Date_Obj": DATE_OBJ, "D/M/Y": DATE_STR,
                                        "Tcode": tcode, "LTP": ltp, "ClosP": closep, "%Chg": pct
                                    })
                            except ValueError:
                                continue
            if records:
                return pd.DataFrame(records)
        except Exception as e:
            print("DSE err:", e)

    return None

def main():
    df_today = fetch_dse_sources()
    if df_today is None or df_today.empty:
        send_telegram(f"⚠️ {DATE_STR} MISS")
        return

    df_today = df_today.sort_values(by="%Chg", ascending=False).reset_index(drop=True)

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
