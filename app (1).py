"""Сургут: БПЛА и актировки. Запуск: python app.py, затем http://localhost:8000"""
import json, os, re, threading, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REGIONS = {"Югра (Сургут)": "Югра", "Тюменская область": "Тюменская область",
           "ЯНАО": "Ямал", "Свердловская область": "Свердловская область",
           "Челябинская область": "Челябинская область", "Курганская область": "Курганская область"}
UA = {"User-Agent": "Mozilla/5.0", "Accept-Language": "ru-RU,ru"}

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=7) as r:
        return r.read().decode("utf-8", "ignore")

def classify(title):
    t = title.lower().replace("ё", "е")
    if not re.search("бпла|беспилот|дрон", t):
        return None
    if re.search(r"отбой|отмен|снят|больше не действ", t):
        return "clear"
    if re.search(r"(объяв|введ|ввел|действует).*(опасност|угроз)|(опасност|угроз).*(объяв|введ|ввел|действует)", t):
        return "alert"
    return None

def drone(item):
    name, query = item
    res = {"region": name, "status": "unknown"}
    try:
        q = urllib.parse.quote(f"{query} беспилотная опасность when:1d")
        root = ET.fromstring(get(f"https://news.google.com/rss/search?q={q}&hl=ru&gl=RU&ceid=RU:ru"))
        found = []
        stem = query.split()[0][:-2].lower() if " " in query else query[:-1].lower()
        for i in root.iter("item"):
            title = i.findtext("title", "")
            status = classify(title)
            if status and stem in title.lower():
                when = parsedate_to_datetime(i.findtext("pubDate")).timestamp()
                found.append((when, status, title, i.findtext("link", "")))
        if found:
            when, status, title, link = max(found)
            res.update(status=status, title=title, link=link, time=when)
    except Exception:
        res["status"] = "error"
    return res

def number(text):
    return float(text.replace("−", "-").replace(",", ".").replace("+", ""))

def weather(source):
    name, url, t_res, w_res = source
    res = {"name": name, "url": url.split("?")[0], "temp": None, "wind": None}
    try:
        page = get(url)
        if name == "Open-Meteo (запасной)":
            cur = json.loads(page)["current"]
            res.update(temp=cur["temperature_2m"], wind=cur["wind_speed_10m"])
        else:
            for key, patterns in (("temp", t_res), ("wind", w_res)):
                for p in patterns:
                    m = re.search(p, page, re.S)
                    if m:
                        res[key] = number(m.group(1))
                        break
    except Exception:
        pass
    return res

NUM = r"([+\-−]?\d+(?:[.,]\d+)?)"
SOURCES = [
    ("Gismeteo", "https://www.gismeteo.ru/weather-surgut-3994/now/",
     [r'"temperatureAir":\[' + NUM, r'now-weather.{0,300}?temperature-value value="' + NUM],
     [r'"windSpeed":\[' + NUM, r'now-info-item wind.{0,400}?speed-value value="' + NUM]),
    ("Яндекс Погода", "https://yandex.ru/pogoda/ru/surgut",
     [r'Текущая температура\D{0,20}?' + NUM, r'"temperature":' + NUM],
     [r'Скорость ветра\D{0,20}?' + NUM, r'"windSpeed":' + NUM]),
    ("Open-Meteo (запасной)", "https://api.open-meteo.com/v1/forecast?latitude=61.25&longitude=73.4"
     "&current=temperature_2m,wind_speed_10m&wind_speed_unit=ms", [], []),
]

SURGUT = timezone(timedelta(hours=5))
AUTO = {}  # последняя автоматическая проверка в 11:30

def schedule():
    done = None
    while True:
        now = datetime.now(SURGUT)
        if (now.hour, now.minute) >= (11, 30) and now.hour < 13 and done != now.date():
            data = [weather(s) for s in SOURCES]
            AUTO.update(time=now.strftime("%d.%m %H:%M"), weather=data)
            if any(x["temp"] is not None for x in data):
                done = now.date()  # иначе повторим попытку
        time.sleep(30)

PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Gamble: Сургут</title>
<style>
:root{color-scheme:light dark}
body{font:17px/1.5 system-ui,sans-serif;max-width:40rem;margin:auto;padding:1.5rem;background:Canvas;color:CanvasText}
button{display:block;width:100%;padding:1.2rem;font-size:2rem;font-weight:800;border:0;border-radius:1rem;background:#15803d;color:#fff;cursor:pointer}
button:disabled{opacity:.6}progress{width:100%;accent-color:#15803d}
.row{border-left:6px solid #888;padding:.3rem .8rem;margin:.6rem 0}
.alert{border-color:#dc2626}.clear{border-color:#15803d}
input{width:5rem;font:inherit}small{opacity:.75}
</style>
<h1>Сургут: БПЛА и актировки</h1>
<button id="go">Gamble</button><progress id="bar" max="10" value="0"></progress><p id="msg" role="status"></p>
<h2>Проверка в 11:30 (вторая смена)</h2><div id="auto">Ещё не выполнялась.</div>
<div id="out"></div>
<h2>Проверить вручную</h2>
<p>Температура <input id="t" type="number" step="0.1"> °C, ветер <input id="w" type="number" min="0" step="0.1"> м/с
<p id="manual"></p>
<p><small>Это не официальное оповещение. Сигналы об угрозе смотрите в каналах РСЧС Югры (в том числе в MAX), экстренный номер 112.
Актировку объявляет город по данным метеостанции: в 6:00 для первой смены и в 11:30 для второй.</small></p>
<script>
const $=id=>document.getElementById(id);
function add(parent,tag,text,cls){const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;parent.append(e);return e}
// Пороги Сургута с января 2026: [ветер меньше, 1–4 классы, 1–8 классы]
function verdict(t,w){
  if(w>=15)return "Ветер от 15 м/с: очные занятия отменяются у всех классов.";
  const row=w<=0?[0,-27,-30]:w<6?[6,-25,-28]:w<11?[11,-23,-26]:[15,-21,-24];
  const say=(n,lim)=>n+" классы: "+(t<=lim?"актировка вероятна":"актировки не ожидается")+" (порог "+lim+" °C)";
  return say("1–8",row[2])+". "+say("1–4",row[1])+".";
}
function manual(){const t=$("t").value,w=$("w").value;$("manual").textContent=t&&w?verdict(+t,+w):""}
$("t").oninput=$("w").oninput=manual;
const names={alert:"объявлена опасность",clear:"объявлен отбой",unknown:"свежих сообщений не найдено, статус неизвестен",error:"проверить не удалось, статус неизвестен"};
async function auto(){
  const a=await fetch("/api/auto").then(r=>r.json());
  if(!a.time)return;
  const el=$("auto");el.textContent="";add(el,"div","Выполнена "+a.time+" по Сургуту");
  for(const x of a.weather)add(el,"div",x.name+": "+(x.temp!==null&&x.wind!==null?x.temp+" °C, ветер "+x.wind+" м/с. "+verdict(x.temp,x.wind):"данные не прочитаны"),"row");
}
auto();setInterval(auto,60000);
$("go").onclick=async()=>{
  $("go").disabled=true;$("out").textContent="";let s=0;$("bar").value=0;
  $("msg").textContent="Проверяю новости и погоду…";
  const timer=setInterval(()=>$("bar").value=++s,1000);
  try{
    const [data]=await Promise.all([fetch("/api/check",{signal:AbortSignal.timeout(20000)}).then(r=>r.json()),new Promise(r=>setTimeout(r,10000))]);
    const out=$("out");
    add(out,"h2","Угроза БПЛА по новостям за сутки");
    for(const d of data.drones){
      const box=add(out,"div","",("row "+d.status));
      add(box,"b",d.region+": "+names[d.status]);
      if(d.title){const a=add(add(box,"div",""),"a",d.title);a.href=d.link;a.target="_blank";
        add(box,"small",new Date(d.time*1000).toLocaleString("ru-RU"))}
    }
    add(out,"h2","Погода и актировка");
    for(const x of data.weather){
      const box=add(out,"div","","row");const a=add(box,"a",x.name);a.href=x.url;a.target="_blank";
      const ok=x.temp!==null&&x.wind!==null;
      add(box,"div",ok?x.temp+" °C, ветер "+x.wind+" м/с. "+verdict(x.temp,x.wind)
        :"Не удалось прочитать данные. Откройте сайт и введите значения ниже.");
    }
    $("msg").textContent="Проверено "+new Date().toLocaleTimeString("ru-RU");
  }catch(e){$("msg").textContent="Проверка не удалась. Статус неизвестен, смотрите официальные каналы."}
  clearInterval(timer);$("bar").value=10;$("go").disabled=false;
};
</script></html>"""

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/check":
            with ThreadPoolExecutor(9) as pool:
                d = pool.map(drone, REGIONS.items())
                w = pool.map(weather, SOURCES)
                body = json.dumps({"drones": list(d), "weather": list(w)}).encode()
            kind = "application/json"
        elif self.path == "/api/auto":
            body, kind = json.dumps(AUTO).encode(), "application/json"
        elif self.path == "/":
            body, kind = PAGE.encode(), "text/html"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

if __name__ == "__main__":
    threading.Thread(target=schedule, daemon=True).start()
    print("Откройте http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), Handler).serve_forever()
