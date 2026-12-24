"""
Reel automat din pozele și clipurile puse în folderul „Reels” din Google Drive.

Cum e făcut clipul (după exemplele de edit Old Chalet):
  - AI-ul alege o TEMĂ și 5 cadre care se potrivesc între ele (aceeași lumină, anotimp, spațiu);
    primul cadru e cel mai spectaculos din temă
  - pozele și clipurile rămân ORIGINALE: nu se măresc, nu se taie, nu li se schimbă culorile sau contrastul;
    dacă nu umplu ecranul, în jur rămâne negru simplu, la fel pe tot clipul
  - toate cadrele unui clip au ACELAȘI format (doar 3:4, doar 9:16 etc.), ca trecerea dintre ele să nu se simtă
  - pozele stau fixe; clipurile filmate își păstrează mișcarea lor
  - treceri line, lungi, dintr-un cadru în altul (fără tăieturi sec, „swipe”-uri sau colaje)
  - textul: un singur text pe tot clipul, o mini-poveste în 3 carduri, sau text pe fiecare cadru;
    primul text e mereu un hook; textele nu se repetă de la un clip la altul

Variația de la un clip la altul se ține minte în stiluri_folosite.json.
O dată pe săptămână caută pe web formatele și sunetele în trend (trenduri.json);
se oprește cu "trenduri_web": false în setari.json.

Mod (setari.json, "mod_reel"):
  - "telegram": trimite clipul, descrierea și hashtag-urile pe Telegram
  - "manual":   salvează clipul și descrierea în folderul gata_de_postat din repository
  - "auto":     publică pe Instagram
"""

import base64
import csv
import datetime
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import publica as p

ROOT = Path(__file__).resolve().parent
LUCRU = ROOT / "_lucru_reel"
MUZICA = ROOT / "muzica"
GATA = ROOT / "gata_de_postat"
ISTORIC_STILURI = ROOT / "stiluri_folosite.json"
TRENDURI = ROOT / "trenduri.json"
ZILE_TRENDURI = 7                 # cât e valabilă o căutare de trenduri
ORE_INTRE_PROGRAMATE = 20         # a doua pornire programată din aceeași zi e doar de rezervă
STOC_MINIM = 15                   # sub atâtea fișiere rămase, primești un avertisment pe Telegram
FOLDER_REELS = "Reels"
MIN_CADRE, MAX_CADRE, MAX_CANDIDATI = 3, 5, 14
FPS = 30
W, H = 1080, 1920
EXT_VIDEO = {".mp4", ".mov", ".m4v"}
MODEL_REZERVA = "claude-haiku-5-5"

# fonturile se descarcă de workflow în ~/fonturi; se pot pune și în folderul „fonturi” din repository
DIRECTOARE_FONTURI = [Path(os.environ.get("FONTURI_DIR", Path.home() / "fonturi")), ROOT / "fonturi"]
FONT_REZERVA = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

ETICHETE = {"instagram": "INSTAGRAM Reel", "tiktok": "TIKTOK"}
TRECERE = 0.8                     # secunde: cât durează trecerea lină dintre două cadre
LATIME_MINIMA = 1000              # pozele mai mici (de exemplu primite pe WhatsApp) ies neclare; se evită
SECUNDE_BAZA = {"instagram": 3.0, "tiktok": 2.6}        # cât stă o poză; un clip filmat stă ~25% mai mult
DURATA_TOTALA = {"instagram": (11.0, 17.0), "tiktok": (9.0, 14.0)}   # secunde, minim și maxim
HASHTAGURI_TOTAL = {"instagram": 10, "tiktok": 5}

# ---------------------------------------------------------------- rețete
CONCEPTE = {
    "pov": "Texte la persoana a doua, ca gândul oaspetelui, uneori începute cu „POV:” sau „tu, …”. "
           "Exemplu de ton: „POV: ai uitat de telefon”.",
    "poveste": "O mini-poveste care curge de la un cadru la altul, ca un jurnal de weekend "
               "(sosirea, seara, dimineața). Fiecare text continuă ideea celui dinainte.",
    "motive": "O listă de motive numerotate: „1. …”, „2. …”. Fiecare cadru e un motiv concret, legat de ce se vede.",
    "intrebare": "Primul text e o întrebare care oprește scroll-ul. Celelalte răspund la ea, cadru cu cadru.",
    "ora": "Momente ale zilei, cu ora în față: „07:40 — …”, „19:00 — …”. Ora trebuie să se potrivească cu lumina din poză.",
    "poetic": "Fraze scurte, calde și liniștite, ca niște gânduri. Fără clișee de agenție de turism.",
    "minimal": "Unul până la trei cuvinte pe cadru, ca niște etichete elegante. Mult spațiu, puține cuvinte.",
}
# formate de hook pentru primul cadru (inspirate din formatele care circulă pe Reels/TikTok)
# id: (cum se scrie, exemplu, text de rezervă dacă AI-ul nu răspunde)
HOOKURI = {
    "pov": ("Începe cu „POV:” și descrie situația celui care e acolo, la persoana a doua.",
            "POV: ai închis laptopul și ai fugit din oraș", "POV: weekendul tău începe aici"),
    "cand": ("Începe cu „Când …” – o situație cu care oricine se identifică, iar cadrul e „răspunsul”.",
             "Când îți promiți un weekend fără telefon", "Când chiar ai nevoie de o pauză"),
    "semn": ("„Ăsta e semnul tău să …” sau „Semn că ai nevoie de …”.",
             "Ăsta e semnul tău să pleci din oraș vineri", "Ăsta e semnul tău să iei o pauză"),
    "nu_pare": ("Surpriză despre loc: nu pare că e aproape de oraș / nu pare România, dar este. "
                "Folosește doar ce e adevărat din locație.",
                "Nu pare, dar e la câțiva km de Iași", "Nu pare, dar e lângă Iași"),
    "salveaza": ("Îndeamnă la salvare pentru mai târziu, legat de un plan concret.",
                 "Salvează pentru weekendul vostru de iarnă", "Salvează pentru weekendul următor"),
    "eticheteaza": ("Îndeamnă la etichetarea unei persoane: „Trimite-i asta cuiva care …” sau „Etichetează …”.",
                    "Trimite-i asta cuiva care îți datorează o vacanță",
                    "Trimite-i asta cuiva care are nevoie de o pauză"),
    "intrebare": ("O întrebare directă, personală, care te face să răspunzi în gând.",
                  "Când ai dormit ultima oară fără alarmă?", "Când ai stat ultima oară fără telefon?"),
    "nu_da_scroll": ("„Nu da scroll dacă …” – o condiție cu care omul se identifică.",
                     "Nu da scroll dacă orașul te-a obosit", "Nu da scroll dacă ai nevoie de liniște"),
    "asa_arata": ("„Așa arată …” – promite să arate ceva anume (un weekend, o dimineață, o seară).",
                  "Așa arată un weekend care chiar te odihnește", "Așa arată un weekend liniștit"),
    "zi_1": ("Format de jurnal: „Ziua 1 la cabană:” sau „Vineri, ora 18:00:” și o acțiune.",
             "Vineri, 18:00: am lăsat orașul în urmă", "Vineri seara, am lăsat orașul în urmă"),
    "rating": ("Format de recenzie sinceră: „Rating sincer: …” sau „Am stat 2 nopți aici. Verdictul:”.",
               "Am stat două nopți aici. Verdictul:", "Weekend aici. Verdictul:"),
}
RITMURI = ["constant", "respiratie"]
TRANZITII = ["fin"]                                  # o singură trecere, lină, peste tot

STILURI_TEXT = {
    # ca textul „clasic” din Instagram/TikTok (exemplul „Cei 7 prieteni cu care ai venit aici”)
    "clasic_alb": dict(fonturi=["Montserrat[wght].ttf"], greutate=500, marime=50, culoare=(255, 255, 255),
                       litere="normal", spatiere=0, aliniere="centru", y=0.28, umbra=True),
    # ca exemplul „Teambuilding-ul NU se ține la birou!”
    "bold_galben": dict(fonturi=["Montserrat[wght].ttf"], greutate=800, marime=60, culoare=(255, 199, 44),
                        litere="normal", spatiere=0, aliniere="centru", y=0.34, umbra=True, umbra_tare=True),
    "bold_alb": dict(fonturi=["Montserrat[wght].ttf"], greutate=800, marime=60, culoare=(255, 255, 255),
                     litere="normal", spatiere=0, aliniere="centru", y=0.34, umbra=True, umbra_tare=True),
    "serif_elegant": dict(fonturi=["PlayfairDisplay-Italic[wght].ttf", "DMSerifDisplay-Italic.ttf"], greutate=500,
                          marime=64, culoare=(255, 255, 255), litere="normal", spatiere=0,
                          aliniere="centru", y=0.30, umbra=True),
    "scris_mana": dict(fonturi=["Caveat[wght].ttf"], greutate=700, marime=86, culoare=(255, 248, 236),
                       litere="normal", spatiere=0, aliniere="centru", y=0.32, umbra=True, rotire=True),
    "minimal": dict(fonturi=["Poppins-Light.ttf"], greutate=300, marime=54, culoare=(255, 255, 255),
                    litere="mici", spatiere=1, aliniere="centru", y=0.30, umbra=True),
}
FORMATE_TEXT = {
    "o_linie": "un singur text care stă pe ecran tot clipul",
    "carduri": "o mini-poveste în 3 texte care se schimbă pe parcursul clipului",
    "pe_cadre": "câte un text scurt pentru fiecare cadru",
}
FINALURI = ["card", "ultimul_cadru", "fara"]

PREFERINTE = {   # ponderi (mai mare = mai des)
    "instagram": {
        "ritm": {"constant": 2, "respiratie": 2},
        "tranzitii": {"fin": 1},
        "text": {"clasic_alb": 4, "bold_galben": 3, "bold_alb": 2, "serif_elegant": 1, "scris_mana": 1, "minimal": 1},
        "format_text": {"o_linie": 3, "carduri": 3, "pe_cadre": 2},
    },
}
PREFERINTE["tiktok"] = PREFERINTE["instagram"]

# exemple reale de ton, din postările Old Chalet (doar ca model de voce, nu se copiază)
EXEMPLE_TON = [
    "Cei 7 prieteni cu care ai venit aici",
    "Reset la 15 minute de oraș",
    "Teambuilding-ul NU se ține la birou!",
    "Între aceiași pereți, vei avea aceleași idei.",
    "Scoate-ți echipa în natură, la doar 15 minute de Iași",
    "…și colegii devin o ECHIPĂ",
    "Rezervă ACUM prima ieșire a anului!",
]
CLISEE_INTERZISE = ["oază", "colț de rai", "evadare", "deconectare", "experiență", "te așteaptă", "răsfăț",
                    "magic", "magie", "perfect", "de neuitat", "refugiu", "paradis", "ascuns", "vibe"]

UNGHIURI = [
    "liniște și deconectare de la oraș",
    "un weekend romantic în doi",
    "vacanță cu familia și copiii",
    "escapadă cu prietenii",
    "weekend de iarnă, cu căldură și șemineu",
    "relaxare totală, cu terasă și natură",
    "sejur de lucru sau de recuperare, departe de agitație",
    "teambuilding sau ieșire cu colegii",
]


# expresii care s-au repetat prea des în descrierile trimise până acum
EXPRESII_TOCITE = ["La cabana A-frame din Bucium, Iași", "fără grabă", "fără să te grăbești", "nu te grăbește nimeni",
                   "cu priveliștea în față", "nimic de bifat", "nu te uiți la ceas", "agitația orașului",
                   "ritmul orașului", "serile se prelungesc", "alege-ți datele", "o pauză adevărată"]


def log(mesaj):
    print(mesaj, flush=True)


# ---------------------------------------------------------------- data, anotimp, ocazii
def acum_ro():
    try:
        from zoneinfo import ZoneInfo
        return datetime.datetime.now(ZoneInfo("Europe/Bucharest"))
    except Exception:          # fără baza de fusuri orare: ora calculatorului
        return datetime.datetime.now()


def paste_ortodox(an):
    a, b, c = an % 4, an % 7, an % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    luna, zi = divmod(d + e + 114, 31)
    return datetime.date(an, luna, zi + 1) + datetime.timedelta(days=13)


def anotimp(zi):
    return ["iarnă", "primăvară", "vară", "toamnă"][zi.month % 12 // 3]


def ocazii_apropiate(zi, zile=24):
    """Sărbătorile și weekendurile lungi din următoarele zile."""
    rez = []
    for an in (zi.year, zi.year + 1):
        paste = paste_ortodox(an)
        lista = [("Valentine's Day", datetime.date(an, 2, 14)), ("Dragobete", datetime.date(an, 2, 24)),
                 ("8 Martie", datetime.date(an, 3, 8)), ("Paște", paste), ("1 Mai", datetime.date(an, 5, 1)),
                 ("Rusalii", paste + datetime.timedelta(days=49)), ("1 Iunie", datetime.date(an, 6, 1)),
                 ("Sfânta Maria", datetime.date(an, 8, 15)), ("Sfânta Parascheva", datetime.date(an, 10, 14)),
                 ("Sfântul Andrei", datetime.date(an, 11, 30)), ("1 Decembrie", datetime.date(an, 12, 1)),
                 ("Crăciun", datetime.date(an, 12, 25)), ("Revelion", datetime.date(an, 12, 31))]
        rez += [(nume, (d - zi).days) for nume, d in lista if 1 <= (d - zi).days <= zile]
    return sorted(rez, key=lambda x: x[1])


def context_data():
    zi = acum_ro().date()
    ocazii = ", ".join(f"{nume} (peste {n} zile)" for nume, n in ocazii_apropiate(zi))
    return (f"Azi e {zi:%d.%m.%Y}, deci acum e {anotimp(zi)}. "
            + (f"Urmează: {ocazii}. Poți folosi cel mult o ocazie, doar dacă se potrivește firesc cu imaginile. " if ocazii else "")
            + "Nu scrie ca și cum acum ar fi alt anotimp (de exemplu „vara aceasta” în decembrie), "
              "chiar dacă imaginile sunt din alt anotimp. Nu afirma că mai sunt locuri libere și nu inventa oferte sau prețuri.")


# ---------------------------------------------------------------- trenduri de pe Reels/TikTok
def scurt(x, n):
    return " ".join(str(x or "").split())[:n]


def citeste_trenduri(raspuns):
    """Păstrează din răspuns doar câmpurile așteptate, scurte. Textul vine de pe web, deci nu e de încredere."""
    date = json_din_text(raspuns)
    if not isinstance(date, dict):
        return None
    formate = [{"nume": scurt(f.get("nume"), 60), "cum": scurt(f.get("cum"), 220), "exemplu": scurt(f.get("exemplu"), 100)}
               for f in date.get("formate") or [] if isinstance(f, dict) and f.get("cum") and f.get("exemplu")]
    sunete = [{"titlu": scurt(s.get("titlu"), 90), "sursa": scurt(s.get("sursa"), 300)}
              for s in date.get("sunete") or []
              if isinstance(s, dict) and s.get("titlu") and str(s.get("sursa", "")).startswith("https://")]
    return {"formate": formate[:6], "sunete": sunete[:4]} if formate or sunete else None


def cauta_trenduri():
    """Caută pe web formatele și sunetele în trend. O căutare e valabilă ZILE_TRENDURI zile."""
    if not p.SETARI.get("trenduri_web", True):
        return {}
    azi = acum_ro().date()
    try:
        vechi = json.loads(TRENDURI.read_text(encoding="utf-8"))
        if 0 <= (azi - datetime.date.fromisoformat(vechi["data"])).days < ZILE_TRENDURI:
            return vechi
    except (OSError, ValueError, KeyError, TypeError):
        pass
    cheie = os.environ.get("ANTHROPIC_API_KEY")
    if not cheie:
        return {}
    cerere = (
        f"Azi e {azi:%d.%m.%Y}. Caută ce e în trend ACUM pe Instagram Reels și TikTok: formate de text de pe primul cadru "
        "și sunete, potrivite pentru o cabană de închiriat din România. Folosește doar surse din ultimele 6 săptămâni. "
        "Alege formate care merg cu poze și clipuri simple, fără oameni care vorbesc, dansează sau joacă o scenă. "
        "Adaptează fiecare format în română naturală. Nu inventa: dacă nu găsești destule, pune mai puține.\n"
        'Răspunsul final e DOAR JSON: {"formate": [{"nume": "numele trendului", "cum": "cum se scrie textul, o propoziție", '
        '"exemplu": "exemplu în română pentru o cabană, maximum 10 cuvinte"}], '
        '"sunete": [{"titlu": "piesă – artist", "sursa": "linkul https al paginii unde ai găsit-o"}]}. '
        "Maximum 6 formate și 4 sunete.")
    mesaje = [{"role": "user", "content": cerere}]
    try:
        for _ in range(3):      # API-ul poate face pauză la căutări lungi (pause_turn); atunci se continuă
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": cheie, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": p.SETARI.get("model_ai", "claude-sonnet-5-5"), "max_tokens": 6000, "messages": mesaje,
                      "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 4}]},
                timeout=240)
            if r.status_code != 200:
                log(f"! Căutarea de trenduri nu a mers ({r.status_code}): {r.text[:200]}")
                return {}
            d = r.json()
            if d.get("stop_reason") != "pause_turn":
                break
            mesaje.append({"role": "assistant", "content": d["content"]})
        bucati = d.get("content", [])
        ultima = max((i for i, b in enumerate(bucati) if b.get("type") == "web_search_tool_result"), default=-1)
        rez = citeste_trenduri("".join(b.get("text", "") for b in bucati[ultima + 1:] if b.get("type") == "text"))
    except (requests.RequestException, ValueError, KeyError) as e:
        log(f"! Căutarea de trenduri nu a mers: {e}")
        return {}
    if not rez:
        log("! Nu am găsit trenduri clare. Folosesc formatele de bază.")
        return {}
    rez["data"] = azi.isoformat()
    if not p.DOAR_TEST:
        TRENDURI.write_text(json.dumps(rez, ensure_ascii=False, indent=1), encoding="utf-8")
    log("Trenduri găsite: " + "; ".join(f["nume"] for f in rez["formate"]))
    return rez


def pune_trend(reteta, trenduri):
    """La jumătate din clipuri, hook-ul folosește un format în trend care nu a mai fost folosit recent."""
    folosite = {((r.get("instagram") or {}).get("trend") or {}).get("nume") for r in stiluri_recente()}
    libere = [f for f in trenduri.get("formate", []) if f["nume"] not in folosite]
    if libere and random.random() < 0.5:
        reteta["trend"] = random.choice(libere)
        reteta["hook"] = "trend"
    return reteta


def stil_tiktok_activ():
    return bool(p.SETARI.get("stil_tiktok", False))


def stiluri_recente():
    try:
        return json.loads(ISTORIC_STILURI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def salveaza_stiluri(retete):
    lista = stiluri_recente()
    lista.append({"data": datetime.datetime.now().isoformat(timespec="minutes"),
                  "programat": PORNIT_DE_PROGRAM, **retete})
    ISTORIC_STILURI.write_text(json.dumps(lista[-12:], ensure_ascii=False, indent=1), encoding="utf-8")


PORNIT_DE_PROGRAM = os.environ.get("GITHUB_EVENT_NAME") == "schedule"


def deja_facut_azi():
    """True dacă pornirea programată de mai devreme a făcut deja reel-ul (pornirile manuale nu contează)."""
    acum = datetime.datetime.now()
    for r in stiluri_recente():
        try:
            ore = (acum - datetime.datetime.fromisoformat(r["data"])).total_seconds() / 3600
        except (KeyError, ValueError):
            continue
        if r.get("programat") and 0 <= ore < ORE_INTRE_PROGRAMATE:
            return True
    return False


def alege(optiuni, evitate=(), ponderi=None):
    """Alege la întâmplare (cu ponderi), evitând valorile folosite recent."""
    optiuni = list(optiuni)
    if ponderi:   # opțiunile cu pondere 0 sunt dezactivate
        optiuni = [o for o in optiuni if ponderi.get(o, 1) > 0] or optiuni
    libere = [o for o in optiuni if o not in evitate] or optiuni
    greutati = [max((ponderi or {}).get(o, 1), 0.001) for o in libere]
    return random.choices(libere, weights=greutati, k=1)[0]


def alege_reteta(platforma, alte_retete=()):
    """O rețetă nouă, diferită de ultimele clipuri și de cealaltă variantă de azi."""
    istoric = [r[platforma] for r in stiluri_recente() if platforma in r]
    recente = istoric[-2:] + list(alte_retete)
    evitate = lambda cheie: {r_.get(cheie) for r_ in recente}
    pref = PREFERINTE[platforma]
    return {
        "concept": alege(CONCEPTE, evitate("concept")),
        "hook": alege(HOOKURI, {x.get("hook") for x in istoric[-5:]} | evitate("hook")),
        "format_text": alege(FORMATE_TEXT, {istoric[-1].get("format_text")} if istoric else set(),
                             pref["format_text"]),
        "ritm": alege(RITMURI, evitate("ritm"), pref["ritm"]),
        "tranzitii": alege(TRANZITII, {istoric[-1].get("tranzitii")} if istoric else set(), pref["tranzitii"]),
        "text": alege(STILURI_TEXT, evitate("text"), pref["text"]),
        "final": alege(FINALURI, evitate("final")),
    }


# ---------------------------------------------------------------- AI
def ai(content, max_tokens=4000):
    """Trimite un mesaj către Claude. Întoarce textul sau None. Loghează erorile."""
    cheie = os.environ.get("ANTHROPIC_API_KEY")
    if not cheie:
        log("! ANTHROPIC_API_KEY lipsește din secrete.")
        return None
    modele = [p.SETARI.get("model_ai", "claude-sonnet-5-5")]
    if MODEL_REZERVA not in modele:
        modele.append(MODEL_REZERVA)
    for model in modele:
        try:
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": cheie, "anthropic-version": "2023-06-01",
                         "content-type": "application/json"},
                json={"model": model, "max_tokens": max_tokens,
                      "messages": [{"role": "user", "content": content}]},
                timeout=180,
            )
        except requests.RequestException as e:
            log(f"! Eroare de rețea la AI ({model}): {e}")
            continue
        if r.status_code == 200:
            text = "".join(b.get("text", "") for b in r.json().get("content", [])).strip()
            if text:
                return text
            log(f"! AI ({model}) a răspuns gol (stop_reason={r.json().get('stop_reason')}).")
            continue
        log(f"! Eroare AI ({model}, {r.status_code}): {r.text[:300]}")
    return None


def imagine_b64(cale: Path):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
            "data": base64.b64encode(cale.read_bytes()).decode()}}


def json_din_text(raspuns):
    if not raspuns:
        return None
    try:
        return json.loads(raspuns[raspuns.find("{"): raspuns.rfind("}") + 1])
    except ValueError:
        return None


def scor_vizual(cale: Path) -> float:
    """Cât de atrăgător e un cadru la prima vedere: culoare, contrast, claritate, expunere corectă."""
    from PIL import ImageStat
    im = Image.open(cale).convert("RGB")
    hsv = im.convert("HSV")
    saturatie = ImageStat.Stat(hsv).mean[1] / 255
    gri = im.convert("L")
    st = ImageStat.Stat(gri)
    contrast = st.stddev[0] / 128
    claritate = ImageStat.Stat(gri.filter(ImageFilter.FIND_EDGES)).mean[0] / 40
    expunere = 1 - abs(st.mean[0] - 125) / 125          # penalizează pozele prea întunecate sau arse
    return 0.35 * saturatie + 0.3 * contrast + 0.15 * min(claritate, 1) + 0.2 * expunere


def teme_recente(n=4):
    return [(r.get("instagram") or {}).get("tema", "") for r in stiluri_recente()[-n:]]


def alege_cadrele_ai(candidati, reteta):
    """AI-ul alege o temă și 5 cadre care se potrivesc între ele (același context).
    Primul e cadrul de deschidere: cel mai frumos din temă. Întoarce (cadre, tema)."""
    recente = [t for t in teme_recente() if t]
    text = (
        f"Ai {len(candidati)} cadre (poze sau capturi din clipuri video) cu o cabană A-frame de închiriat. "
        "Faci un Reel scurt din 5 dintre ele.\n"
        "PASUL 1 – TEMA: alege o temă comună, astfel încât toate cadrele să pară din ACELAȘI context, "
        "ca și cum ar fi fost filmate în aceeași zi. De exemplu: aceeași lumină (toate ziua / toate apus / toate seara), "
        "același anotimp (nu amesteca zăpada cu verdeața), același spațiu sau o plimbare logică prin cabană "
        "(de afară înăuntru). Nu amesteca poze de zi cu poze de noapte, sau iarna cu vara. "
        f"Acum e {anotimp(acum_ro().date())}: dacă ai cel puțin 4 cadre potrivite cu anotimpul de acum sau neutre "
        "(interior, șemineu, seară), alege tema dintre ele. Altfel, alege cea mai frumoasă temă disponibilă.\n"
        "PASUL 2 – CADRELE: alege exact 5 cadre din tema aceea (4 dacă nu găsești 5 potrivite; minimum 3). "
        "Fără cadre aproape identice.\n"
        "PASUL 3 – DESCHIDEREA: primul cadru e cel care oprește scroll-ul. Alege-l pe cel mai spectaculos din temă "
        "(lumină frumoasă, cabana întreagă, priveliște largă, șemineul aprins). Nu un detaliu banal sau o poză întunecată.\n"
        "PASUL 4 – ORDINEA: celelalte cadre într-o ordine firească, ca o plimbare sau ca trecerea timpului. "
        "Cadrele curg lin unul în altul, deci pune alăturate cadrele cu lumină și culori apropiate "
        "(nu trece direct de la unul foarte luminos la unul întunecat).\n"
        + (f"Teme folosite recent (alege alta, dacă se poate): {'; '.join(recente)}.\n" if recente else "")
        + 'Răspunde DOAR cu JSON: {"tema": "tema în câteva cuvinte", "deschidere": numărul cadrului de deschidere, '
        '"ordine": [numerele cadrelor alese, primul fiind cel de deschidere]}'
    )
    continut = []
    for i, c in enumerate(candidati, 1):
        eticheta = "clip video" if c["tip"] == "video" else "poză"
        continut.append({"type": "text", "text": f"Cadrul {i} ({eticheta}):"})
        continut.append(imagine_b64(c["mic"]))
    continut.append({"type": "text", "text": text})

    date = json_din_text(ai(continut))
    try:
        numere = [int(n) - 1 for n in date["ordine"]]
        try:
            deschidere = int(date.get("deschidere")) - 1
            if 0 <= deschidere < len(candidati):
                numere = [deschidere] + [n for n in numere if n != deschidere]
        except (TypeError, ValueError):
            pass
        ordine, vazute = [], set()
        for n in numere:
            if 0 <= n < len(candidati) and n not in vazute:
                vazute.add(n)
                ordine.append(candidati[n])
        if len(ordine) >= MIN_CADRE:
            tema = str(date.get("tema") or "").strip()
            log(f"Tema clipului: {tema or '-'} | deschidere: {ordine[0]['f']['name']}")
            return ordine[:MAX_CADRE], tema
    except (TypeError, ValueError, KeyError):
        pass
    log("! AI-ul nu a ales cadrele. Pun primul cadrul cu cel mai bun scor vizual, restul la întâmplare.")
    sortate = sorted(candidati, key=lambda c: scor_vizual(c["mic"]), reverse=True)
    rest = sortate[1:MAX_CADRE]
    random.shuffle(rest)
    return [sortate[0]] + rest, ""


def texte_recente(n=10):
    texte = []
    for r in stiluri_recente()[-n:]:
        for platforma in ("instagram", "tiktok"):
            texte += (r.get(platforma) or {}).get("texte", [])
    return [t for t in texte if t]


def citeste_texte(raspuns, n):
    """Citește lista de texte din răspunsul AI: întâi ca JSON, apoi tolerant, rând cu rând („1: text”)."""
    date = json_din_text(raspuns)
    if isinstance(date, dict) and isinstance(date.get("texte"), list):
        return [str(t) for t in date["texte"]]
    if not raspuns:
        return None
    import re
    randuri = {}
    for linie in raspuns.splitlines():
        m = re.match(r'\s*(?:cadrul\s*)?(\d+)\s*[:.)\-–]\s*(.*)$', linie, re.I)
        if m and 1 <= int(m.group(1)) <= n:
            randuri[int(m.group(1))] = m.group(2)
    if len(randuri) >= max(2, n - 1):
        return [randuri.get(i, "") for i in range(1, n + 1)]
    return None


def curata_text(t, maxim_cuvinte):
    t = str(t or "").strip().strip('"„”“«»').strip().rstrip(".")
    if t.lower() in ("", "-", "—", "nimic", "fără text", "(fără text)", "null", "none"):
        return ""
    if "\n" in t or len(t.split()) > maxim_cuvinte:
        return ""
    return t


def cuvinte_interzise():
    """Clișeele, plus facilitățile care nu sunt trecute în setari.json."""
    despre = p.SETARI.get("despre_cabana", "").lower()
    return [c.lower() for c in CLISEE_INTERZISE] + [f for f in ("saun", "ciubăr", "jacuzzi", "piscin") if f not in despre]


def citeste_variante(raspuns, k):
    """Variantele de text valide: complete, destul de scurte și fără clișee interzise."""
    date = json_din_text(raspuns)
    bune = []
    for v in (date.get("variante") if isinstance(date, dict) else None) or []:
        brute = v.get("texte") if isinstance(v, dict) else None
        if not isinstance(brute, list) or len(brute) != k:
            continue
        texte = [curata_text(t, 12 if j == 0 else 10) for j, t in enumerate(brute)]
        cu_cliseu = any(c in t.lower() for c in cuvinte_interzise() for t in texte)
        if texte[0] and texte[-1] and sum(bool(t) for t in texte) >= k - 1 and not cu_cliseu:
            bune.append(texte)
    return bune


def alege_varianta(variante, hook_cum, tema):
    """Un „redactor” separat alege varianta care sună cel mai natural. None dacă nu e nicio variantă bună."""
    if not variante:
        return None
    if len(variante) == 1:
        return variante[0]
    lista = "\n".join(f"{i}. " + " / ".join(t or "(fără text)" for t in v) for i, v in enumerate(variante, 1))
    date = json_din_text(ai([{"type": "text", "text":
        "Ești un redactor exigent. Alege textul de pe ecran pentru un Reel cu o cabană de închiriat.\n"
        f"Tema imaginilor: {tema}\nFormatul cerut pentru primul text: {hook_cum}\nVARIANTE:\n{lista}\n"
        "Criterii, în ordine: română corectă; sună ca un om, nu ca o reclamă sau ca un AI; primul text te face să rămâi; "
        "e concret; ai trimite clipul unui prieten.\n"
        'Răspunde DOAR cu JSON: {"alegere": numărul variantei}'}], max_tokens=1500))
    try:
        ales = int(date["alegere"]) - 1
        if 0 <= ales < len(variante):
            return variante[ales]
    except (TypeError, ValueError, KeyError):
        pass
    return variante[0]


def intervale_text(format_text, n):
    """Pe ce cadre stă fiecare text: listă de (primul_cadru, ultimul_cadru)."""
    if format_text == "o_linie" or n < 3:
        return [(0, n - 1)]
    if format_text == "carduri":
        a = max(1, n // 3 + (1 if n % 3 == 2 else 0))
        b = max(a + 1, n - max(1, n // 3))
        return [(0, a - 1), (a, b - 1), (b, n - 1)]
    return [(i, i) for i in range(n)]


def texte_reel(cadre, note_text, platforma, reteta):
    """Textele de pe ecran. Întoarce o listă de (text, primul_cadru, ultimul_cadru).
    Primul text e mereu un hook în formatul ales. Texte naturale, diferite de cele folosite recent."""
    n = len(cadre)
    intervale = intervale_text(reteta["format_text"], n)
    k = len(intervale)
    if reteta.get("trend"):
        hook_cum, hook_ex = reteta["trend"]["cum"], reteta["trend"]["exemplu"]
        hook_rezerva = random.choice(list(HOOKURI.values()))[2]
    else:
        hook_cum, hook_ex, hook_rezerva = HOOKURI.get(reteta.get("hook"), HOOKURI["pov"])
    tema = reteta.get("tema") or "(nespecificată)"

    if reteta["format_text"] == "o_linie" or k == 1:
        sarcina = ("Scrie UN SINGUR text, care stă pe ecran tot clipul, peste toate cadrele "
                   "(cum e „Cei 7 prieteni cu care ai venit aici”). El e hook-ul. Maximum 10 cuvinte.")
    elif reteta["format_text"] == "carduri":
        sarcina = ("Scrie 3 texte care spun o mini-poveste și se schimbă pe parcursul clipului: "
                   f"textul 1 stă pe cadrele {intervale[0][0] + 1}–{intervale[0][1] + 1} și e hook-ul; "
                   f"textul 2 stă pe cadrele {intervale[1][0] + 1}–{intervale[1][1] + 1} și spune ce primești "
                   "sau ce se schimbă când ajungi aici; "
                   f"textul 3 stă pe cadrele {intervale[2][0] + 1}–{intervale[2][1] + 1} și e un îndemn firesc "
                   "la rezervare. Fiecare maximum 9 cuvinte. Ca model de construcție (NU de conținut): "
                   "„Teambuilding-ul NU se ține la birou!” → „Între aceiași pereți, vei avea aceleași idei.” → "
                   "„Rezervă ACUM prima ieșire a anului!”")
    else:
        sarcina = (f"Scrie câte un text pentru fiecare dintre cele {n} cadre, legat de ce se vede în ACEL cadru. "
                   f"Primul e hook-ul (maximum 9 cuvinte), celelalte 2–6 cuvinte, în vocea: {CONCEPTE[reteta['concept']]} "
                   "Unul dintre cadrele din mijloc poate rămâne fără text (\"\").")

    recente = texte_recente()
    reguli = [
        f"HOOK-UL (primul text) are formatul: {hook_cum} Exemplu de format (NU îl copia): „{hook_ex}”. "
        "Trebuie să trezească o emoție sau curiozitate și să se potrivească cu tema și cu cadrele. "
        "Nu descrie poza („Bucătărie cu cărămidă” e GREȘIT).",
        "Scrie ca proprietarul cabanei care postează de pe telefon, nu ca o agenție de turism și nu ca un robot. "
        "Propoziții simple, cum vorbește lumea. Poți scrie fără majusculă la început sau poți scoate în evidență "
        "un singur cuvânt cu MAJUSCULE, ca în exemple. Ton cald, direct, puțin jucăuș.",
        "Exemple reale din postările cabanei, doar ca model de voce (NU le copia): "
        + " | ".join(EXEMPLE_TON) + ".",
        "Cuvinte interzise (sună a reclamă generată): " + ", ".join(CLISEE_INTERZISE) + ".",
        "Fără emoji, fără hashtag-uri, fără numele cabanei în hook. Nu folosi ghilimele drepte (\").",
        f"Tema cadrelor alese: {tema}. Textele trebuie să se potrivească temei "
        "(nu vorbi de zăpadă pe poze de vară, de seară pe poze de zi).",
        "Folosește doar informații adevărate: " + p.SETARI.get("despre_cabana", "")
        + ". Locație: " + p.SETARI.get("locatie", "") + ".",
        "Nu pomeni facilități care nu apar în informațiile de mai sus, chiar dacă par să se vadă în imagini "
        "(de exemplu saună sau ciubăr). Exemplul de format e doar un model: nu prelua din el munte, zăpadă sau altceva neadevărat.",
        "Fii concret: un moment pe care omul și-l poate imagina bate orice adjectiv. Română corectă, cu diacritice.",
        context_data(),
    ]
    if recente:
        reguli.append("TEXTE FOLOSITE ÎN CLIPURILE RECENTE – nu le repeta, nu le reformula și nu începe "
                      "cu aceleași 2 cuvinte ca vreunul dintre ele: " + " | ".join(recente[:30]))
    if reteta["final"] == "ultimul_cadru" and reteta["format_text"] == "pe_cadre":
        reguli.append(f"Textul de pe cadrul {n} e o invitație scurtă și firească la rezervare.")

    imagini = []
    for i, c in enumerate(cadre, 1):
        imagini.append({"type": "text", "text": f"Cadrul {i}:"})
        imagini.append(imagine_b64(c["mic"]))
    baza = ("Scrii textul de pe ecran pentru un Reel cu o cabană A-frame de închiriat.\n"
            f"SARCINA: {sarcina}\nREGULI:\n" + "\n".join("- " + r_ for r_ in reguli)
            + "\nNote de la proprietar: " + (note_text or "(niciuna)"))

    # întâi 3 variante diferite, din care o a doua întrebare o alege pe cea mai bună
    lista = alege_varianta(citeste_variante(ai(imagini + [{"type": "text", "text": baza +
        "\nScrie 3 VARIANTE cu idei cu adevărat diferite, nu aceeași idee reformulată."
        f'\nRăspunde DOAR cu JSON: {{"variante": [{{"texte": [{k} text{"e" if k > 1 else ""}]}}, '
        f'{{"texte": [...]}}, {{"texte": [...]}}]}}'}]), k), hook_cum, tema)
    if lista is None:
        lista = citeste_texte(ai(imagini + [{"type": "text", "text": baza +
            f'\nRăspunde DOAR cu JSON: {{"texte": [{k} text{"e" if k > 1 else ""}]}}'}]), k)
    if lista is None:
        log("! Textele nu au venit în format JSON. Le cer încă o dată, rând cu rând.")
        lista = citeste_texte(ai(imagini + [{"type": "text", "text": baza +
            f"\nRăspunde cu exact {k} rânduri, fără alt text, în forma:\n1: text\n"
            + ("2: text\n…\n" if k > 1 else "")}]), k)
    if lista is None:
        log("! AI-ul nu a dat textele. Pun un hook de rezervă.")
        lista = [""] * k

    lista = (lista + [""] * k)[:k]
    texte = [curata_text(t, 12 if j == 0 else 10) for j, t in enumerate(lista)]
    jos = cuvinte_interzise()
    for j, t in enumerate(texte):
        if any(c in t.lower() for c in jos):
            log(f"! Textul „{t}” conține un clișeu interzis; îl scot.")
            texte[j] = ""
    if not texte[0]:
        texte[0] = hook_rezerva
        log(f"! Hook-ul lipsea; folosesc hook-ul de rezervă: {hook_rezerva}")
    return [(t, a, b) for t, (a, b) in zip(texte, intervale) if t]


def descrieri_anterioare(n=5):
    fisier = ROOT / "istoric.csv"
    if not fisier.exists():
        return []
    with fisier.open(encoding="utf-8", newline="") as f:
        randuri = list(csv.DictReader(f))
    return [(r.get("descriere") or "")[:300] for r in randuri[-n:] if r.get("descriere")]


def descriere_reel(note_text: str, texte: list, platforma: str, concept: str):
    """Descriere de vânzare, diferită pentru fiecare clip, bazată pe detaliile cabanei,
    pe textele de pe ecran și pe conceptul clipului. Nu primește imaginea."""
    anterioare = descrieri_anterioare()
    evitare = (
        "REGULI DE VARIETATE:\n"
        "- NU încheia descrierea cu capacitatea cabanei sau cu animalele de companie. "
        "Dacă le menționezi, fă-o cel mult o dată, în treacăt, și doar dacă se leagă de unghiul ales.\n"
        "- Nu repeta fraze, expresii sau îndemnuri din descrierile de mai jos.\n"
        "- Începe și încheie diferit față de descrierile anterioare.\n"
        "- Expresii tocite, folosite prea des până acum, pe care NU le mai folosi: " + "; ".join(EXPRESII_TOCITE) + ".\n"
        "- Spune o singură dată unde e cabana, de fiecare dată altfel (de exemplu „în Bucium, lângă Iași”, "
        "„la noi, la Old Chalet”).\n"
        f"- {context_data()}\n"
        "- Nu pomeni saună, ciubăr sau alte facilități care nu apar în detaliile cabanei.\n"
        "- Română corectă, cu diacritice. Recitește textul înainte să răspunzi.\n"
        + ("DESCRIERI ANTERIOARE (nu le repeta):\n- " + "\n- ".join(anterioare) + "\n" if anterioare else "")
        + "\n"
    )
    context = (
        "Scrii descrierea unei postări (Reel sau TikTok) pentru o cabană de închiriat. "
        "Scopul este să convingi oamenii să facă o rezervare.\n\n"
        f"DETALII DESPRE CABANĂ (folosește doar acestea, nu inventa):\n{p.SETARI.get('despre_cabana', '')}\n"
        f"Locație: {p.SETARI.get('locatie', '')}\n"
        f"Contact: {p.SETARI.get('contact', '')}\n\n"
        f"TEXTELE DE PE ECRANUL ACESTUI CLIP: {' | '.join(texte) if texte else '(niciunul)'}\n"
        f"STILUL CLIPULUI: {CONCEPTE[concept]} Descrierea păstrează aceeași atmosferă, dar e scrisă normal.\n"
        f"Notă de la proprietar (dacă există): {note_text or '(niciuna)'}\n\n"
    )
    limita = max(1, HASHTAGURI_TOTAL[platforma] - len(p.SETARI.get("hashtaguri_fixe", [])))
    hashtaguri_cerinta = (
        f"HASHTAG-URI: {limita} în total, fără #, fără spații, fără duplicate. "
        "Amestecă câteva locale (Iași, Moldova, România) cu câteva de nișă (cabană A-frame, escapadă, weekend în natură). "
        "Nu pune hashtag-uri nerelevante.\n"
    )
    if platforma == "tiktok":
        reguli = (
            "PAȘI:\n"
            "1. Alege un unghi care se potrivește cu textele de pe ecran: " + "; ".join(UNGHIURI) + ".\n"
            "2. Scrie 1–2 propoziții scurte, direct, cu o întrebare sau o provocare la început sau la final. "
            "Fără „Un weekend…” sau „Bine ai venit…”.\n"
            "3. Alege 1–2 detalii concrete din descrierea cabanei.\n"
            "4. Maximum 1 emoji. Încheie cu un îndemn scurt și cu „Link în bio”.\n"
        )
    else:
        reguli = (
            "PAȘI:\n"
            "1. Alege un unghi dintre cele de mai jos, cel care se potrivește cel mai bine cu textele "
            "de pe ecran. Unghiuri: " + "; ".join(UNGHIURI) + ".\n"
            "2. Alege 2–3 detalii concrete din descrierea cabanei, potrivite cu unghiul. Nu le enumera pe toate.\n"
            "3. Scrie 2–3 propoziții, ton serios, cald și încrezător, fără exagerări și fără superlative goale. "
            "Începe direct cu ideea, nu cu „Un weekend…” sau „Bine ai venit…”.\n"
            "4. Nu descrie un detaliu vizual din clip (acoperiș, horn, o cameră, un obiect). "
            "Vorbește despre experiență și despre ce primește oaspetele.\n"
            "5. Maximum 2 emoji. Încheie cu un îndemn clar la rezervare și cu contactul"
            + (" sau cu „Link în bio”." if not p.SETARI.get("link_rezervare", "").strip() else ". Scrie „Link în bio”.") + "\n"
        )

    date = json_din_text(ai([{"type": "text", "text": context + evitare + reguli + hashtaguri_cerinta +
        f'Răspunde DOAR cu JSON: {{"text": "descrierea", "hashtaguri": ["{limita} hashtag-uri, fără #"]}}'}]))
    if date and date.get("text"):
        return p.construieste_descriere(date["text"], list(date.get("hashtaguri", []))[:limita])

    log("! Răspunsul în JSON nu s-a putut citi, cer textul simplu.")
    simplu = ai([{"type": "text", "text": context + evitare + reguli +
        "Răspunde doar cu textul descrierii, fără JSON și fără hashtag-uri."}])
    if simplu:
        return p.construieste_descriere(simplu.strip().strip('"„”“'), [])

    log("! AI-ul nu a răspuns. Folosesc descrierea implicită.")
    return p.descriere_implicita()


# ---------------------------------------------------------------- pregătirea cadrelor
def ruleaza(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg a eșuat:\n{r.stderr[-1500:]}")
    return r


def info_video(cale: Path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=color_transfer:format=duration", "-of", "json", str(cale)],
        capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        durata = float(d.get("format", {}).get("duration", 0) or 0)
        transfer = (d.get("streams") or [{}])[0].get("color_transfer", "")
    except ValueError:
        durata, transfer = 0.0, ""
    return durata, transfer in ("arib-std-b67", "smpte2084")


# clip care nu are exact formatul ecranului (9:16): apare ÎNTREG, nemărit și netăiat, pe negru simplu
FILTRU_INTREG = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,"
                 f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black")
FILTRU_ORIZONTAL = FILTRU_INTREG
FILTRU_VERTICAL = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}"


def dimensiuni_video(cale: Path):
    """(lățime, înălțime) așa cum se vede clipul pe telefon, ținând cont de rotire; (0, 0) dacă nu se poate citi."""
    r_ = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height:stream_tags=rotate:stream_side_data=rotation", "-of", "json", str(cale)],
        capture_output=True, text=True)
    try:
        st = (json.loads(r_.stdout).get("streams") or [{}])[0]
        w, h = int(st.get("width", 0)), int(st.get("height", 0))
        rot = st.get("tags", {}).get("rotate")
        for sd in st.get("side_data_list", []) or []:
            if "rotation" in sd:
                rot = sd["rotation"]
        if rot is not None and abs(int(float(rot))) % 180 == 90:
            w, h = h, w
        return w, h
    except (ValueError, TypeError):
        return 0, 0


FORMATE = {"9:16": 9 / 16, "2:3": 2 / 3, "3:4": 3 / 4, "4:5": 4 / 5, "1:1": 1.0, "5:4": 5 / 4, "4:3": 4 / 3,
           "3:2": 3 / 2, "16:9": 16 / 9}


def formatul(w, h):
    """Formatul cel mai apropiat. Panoramele și formatele neobișnuite sunt „altul”."""
    if not w or not h:
        return "altul"
    nume = min(FORMATE, key=lambda k: abs(math.log(w / h / FORMATE[k])))
    return nume if abs(math.log(w / h / FORMATE[nume])) < 0.035 else "altul"


def formate_folosibile(candidati, minim):
    """Formatele care au destule cadre pentru un clip întreg."""
    nr = {}
    for c in candidati:
        nr[c["format"]] = nr.get(c["format"], 0) + 1
    return {f: n for f, n in nr.items() if f != "altul" and n >= minim}


def acelasi_format(candidati):
    """Păstrează doar cadre cu același format, ca imaginea să nu își schimbe mărimea în timpul clipului.
    Alternează formatele de la un clip la altul, când are de unde alege."""
    clare = [c for c in candidati if not c.get("mica")]
    for lista, minim in ((clare, MAX_CADRE), (clare, MIN_CADRE), (candidati, MIN_CADRE)):
        nr = formate_folosibile(lista, minim)
        if nr:
            ultimul = [(r.get("instagram") or {}).get("format") for r in stiluri_recente()[-1:]]
            ales = alege(nr, evitate=ultimul, ponderi=nr)
            log(f"Formatul clipului: {ales} ({nr[ales]} cadre potrivite)")
            return [c for c in lista if c["format"] == ales], ales
    log("! Nu sunt destule cadre cu același format; le folosesc pe cele disponibile.")
    return candidati, "amestecat"


# culori video standard (BT.709, gama limitată): fără ele, playerele și rețelele pot schimba contrastul și nuanțele
ETICHETA_CULORI = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
CULORI_POZA = f"scale=in_range=pc:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,{ETICHETA_CULORI}"
CULORI_VIDEO = f"scale=out_range=tv:out_color_matrix=bt709,{ETICHETA_CULORI}"


def filtru_hdr(hdr):
    if not hdr:
        return ""
    return ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def in_srgb(img):
    """Pozele de iPhone au culori „Display P3”. Convertite corect, arată în clip ca în telefon."""
    icc = img.info.get("icc_profile")
    if icc:
        try:
            import io
            from PIL import ImageCms
            return ImageCms.profileToProfile(img, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                             ImageCms.createProfile("sRGB"), outputMode="RGB")
        except Exception as e:      # profil stricat sau bibliotecă lipsă: poza rămâne ca în fișier
            log(f"! Nu am putut converti profilul de culoare ({type(e).__name__}).")
    return img.convert("RGB")


def pregateste_poza(sursa: Path, dest: Path) -> Path:
    """Poza originală, întreagă: nu se taie, nu se mărește și nu i se schimbă culorile sau contrastul.
    E doar micșorată cât să încapă pe ecran; în jurul ei rămâne negru simplu."""
    img = in_srgb(ImageOps.exif_transpose(Image.open(sursa)))
    scara = min(W / img.width, H / img.height, 1.0)
    if scara < 1:
        img = img.resize((round(img.width * scara), round(img.height * scara)), Image.LANCZOS)
    ecran = Image.new("RGB", (W, H), (0, 0, 0))
    ecran.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
    ecran.save(dest, "JPEG", quality=98, subsampling=0)
    return dest


def cel_mai_bun_moment(sursa: Path, i: int, durata: float, hdr: bool, orizontal: bool):
    """Pentru clipurile lungi: compară 3 momente și îl păstrează pe cel mai reușit vizual.
    Întoarce (captura, secunda)."""
    momente = [min(1.5, max(0.0, durata / 2))]
    if durata >= 6:
        momente += [durata * 0.45, durata * 0.75]
    variante = []
    for k, t in enumerate(momente):
        try:
            c = captura_video(sursa, LUCRU / f"cadru_{i}_{k}.jpg", durata, hdr, orizontal, t)
            variante.append((scor_vizual(c), c, t))
        except (RuntimeError, OSError):
            continue
    if not variante:
        raise RuntimeError(f"Nu pot citi clipul {sursa.name}.")
    _, c, t = max(variante, key=lambda v: v[0])
    return c, t


def captura_video(sursa: Path, dest: Path, durata: float, hdr: bool, orizontal=True, t=None) -> Path:
    if t is None:
        t = min(1.5, max(0.0, durata / 2))
    ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(sursa),
             "-frames:v", "1", "-filter_complex",
             filtru_hdr(hdr) + (FILTRU_ORIZONTAL if orizontal else FILTRU_VERTICAL),
             "-q:v", "2", str(dest)])
    return dest


def miniatura(sursa: Path, dest: Path) -> Path:
    im = Image.open(sursa)
    im.thumbnail((400, 400))
    im.convert("RGB").save(dest, "JPEG", quality=80)
    return dest


# ---------------------------------------------------------------- planul de montaj
def plan_durate(cadre, platforma, ritm):
    """Cât stă fiecare cadru. Pozele stau fixe ~2,4 s; clipurile filmate puțin mai mult."""
    b = SECUNDE_BAZA[platforma]
    d = [b * (1.25 if c["tip"] == "video" else 1.0) for c in cadre]
    if ritm == "respiratie" and len(d) > 2:
        d[random.randrange(1, len(d))] *= 1.35        # un cadru „respiră” mai mult
    d[0] += 0.4                                        # timp să citești hook-ul
    return [max(1.4, round(x * random.uniform(0.94, 1.06) * FPS) / FPS) for x in d]


def plan_tranzitii(n, durate):
    """Aceeași trecere lină între toate cadrele: (tip, secunde)."""
    return [("fade", round(min(TRECERE, min(durate[i], durate[i + 1]) * 0.35), 3)) for i in range(n - 1)]


def randeaza_segment(cadru, durata, dest: Path) -> Path:
    """Un cadru al clipului. Pozele stau FIXE (fără zoom); clipurile filmate își păstrează mișcarea lor."""
    N = max(2, int(round(durata * FPS)))
    comun = ["-c:v", "libx264", "-preset", "fast", "-crf", "12", "-pix_fmt", "yuv420p", "-an"]
    if cadru["tip"] == "video":
        src_durata, hdr = cadru["durata"], cadru["hdr"]
        start = 0.5 if src_durata >= durata + 0.8 else max(0.0, (src_durata - durata) / 2)
        if cadru.get("moment") is not None and src_durata >= durata + 0.8:   # momentul cel mai reușit din clip
            start = min(max(0.3, cadru["moment"] - 0.8), src_durata - durata - 0.3)
        incadrare = FILTRU_VERTICAL if cadru.get("ecran_intreg") else FILTRU_INTREG
        vf = (filtru_hdr(hdr) + f"fps={FPS}," + incadrare + ","
              f"{CULORI_VIDEO},setsar=1,tpad=stop_mode=clone:stop_duration={durata + 1},format=yuv420p")
        ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}",
                 "-i", str(cadru["sursa"]), "-filter_complex", vf, "-frames:v", str(N), *comun, str(dest)])
        return dest
    ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-loop", "1", "-framerate", str(FPS),
             "-i", str(cadru["cadru"]), "-vf", f"{CULORI_POZA},setsar=1,format=yuv420p", "-frames:v", str(N), *comun, str(dest)])
    return dest


# ---------------------------------------------------------------- text
def font(nume_stil, marime):
    st = STILURI_TEXT[nume_stil]
    for nume in st["fonturi"]:
        for d in DIRECTOARE_FONTURI:
            cale = d / nume
            if cale.exists():
                f = ImageFont.truetype(str(cale), marime)
                try:
                    if f.get_variation_axes():
                        f.set_variation_by_axes([st["greutate"]])
                except (OSError, AttributeError):
                    pass
                return f
    for cale in FONT_REZERVA:
        if Path(cale).exists():
            return ImageFont.truetype(cale, int(marime * 0.85))
    return ImageFont.load_default(size=marime)


def transforma(text, st):
    if st["litere"] == "mari":
        return text.upper()
    if st["litere"] == "mici":
        return text.lower()
    return text


def latime(text, f, spatiere):
    """Lățimea unui text; cu spațiere între litere se măsoară literă cu literă, ca la desenare."""
    if spatiere == 0:
        return f.getlength(text)
    cuvinte = text.split(" ")
    l = sum(sum(f.getlength(c) for c in cuv) + spatiere * max(0, len(cuv) - 1) for cuv in cuvinte)
    return l + (len(cuvinte) - 1) * (f.getlength(" ") + 2 * spatiere)


def rupe_randuri(text, f, spatiere, maxim):
    cuvinte = text.split()
    if latime(text, f, spatiere) <= maxim or len(cuvinte) < 2:
        return [cuvinte]
    best = None
    for k in range(1, len(cuvinte)):
        a, b = " ".join(cuvinte[:k]), " ".join(cuvinte[k:])
        m = max(latime(a, f, spatiere), latime(b, f, spatiere))
        if best is None or m < best[0]:
            best = (m, [cuvinte[:k], cuvinte[k:]])
    return best[1]


def marime_comuna(texte, nume_stil, start=None):
    st = STILURI_TEXT[nume_stil]
    maxim = W * (0.72 if st["aliniere"] == "centru" else 0.80)
    marime = start or st["marime"]
    while marime > 28:
        f = font(nume_stil, marime)
        ok = True
        for t in texte:
            randuri = rupe_randuri(transforma(t, st), f, st["spatiere"], maxim)
            if len(randuri) > 2 or any(latime(" ".join(r), f, st["spatiere"]) > maxim for r in randuri):
                ok = False
                break
        if ok:
            return marime
        marime -= 2
    return marime


def zona_luminoasa(cale_cadru: Path, nume_stil) -> bool:
    """True dacă zona unde stă textul e luminoasă (cer, perete alb) și textul alb s-ar citi greu."""
    st = STILURI_TEXT[nume_stil]
    if st.get("cutie"):
        return False
    img = Image.open(cale_cadru).convert("L")
    y = int(H * st["y"])
    x0, x1 = (int(W * 0.15), int(W * 0.85)) if st["aliniere"] == "centru" else (int(W * 0.06), int(W * 0.75))
    zona = img.crop((x0, max(0, y - 90), x1, min(H, y + 90)))
    hist = zona.histogram()            # 256 valori: câți pixeli au fiecare nivel de luminozitate
    total = sum(hist)
    luminosi = sum(hist[176:]) / total
    medie = sum(i * n for i, n in enumerate(hist)) / total
    return luminosi > 0.25 or medie > 145


def deseneaza_text(text, nume_stil, marime, nr_cuvinte=None, unghi=0.0, umbrire=False):
    """Desenează textul (sau doar primele nr_cuvinte, la pozițiile finale) pe o imagine transparentă
    decupată. Întoarce (imagine, x, y) - poziția pe cadrul 1080x1920."""
    st = STILURI_TEXT[nume_stil]
    f = font(nume_stil, marime)
    txt = transforma(text, st)
    maxim = W * (0.72 if st["aliniere"] == "centru" else 0.80)
    randuri = rupe_randuri(txt, f, st["spatiere"], maxim)
    asc, desc = f.getmetrics()
    inaltime_rand = int((asc + desc) * 1.12)
    latimi = [latime(" ".join(r), f, st["spatiere"]) for r in randuri]
    bloc_w, bloc_h = int(max(latimi)), inaltime_rand * len(randuri)

    pad_x, pad_y = (int(marime * 0.55), int(marime * 0.30)) if st.get("cutie") else (
        (int(marime * 1.7), int(marime * 1.5)) if umbrire else (30, 30))
    linie_h = 26 if st.get("linie") else 0
    cw, ch = bloc_w + 2 * pad_x, bloc_h + 2 * pad_y + linie_h
    strat = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    umbra = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    d, du = ImageDraw.Draw(strat), ImageDraw.Draw(umbra)
    culoare = st["culoare"] + (255,)

    if st.get("cutie"):
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=int(marime * 0.45), fill=st["cutie"])
    if st.get("linie"):
        d.line([(pad_x, pad_y), (pad_x + 70, pad_y)], fill=culoare, width=3)
        du.line([(pad_x, pad_y + 2), (pad_x + 70, pad_y + 2)], fill=(0, 0, 0, 140), width=3)

    index = 0
    for r_i, cuvinte in enumerate(randuri):
        lw = latimi[r_i]
        x0 = pad_x + ((bloc_w - lw) / 2 if st["aliniere"] == "centru" else 0)
        y0 = pad_y + linie_h + r_i * inaltime_rand
        x = x0
        sp = st["spatiere"]
        for c_i, cuv in enumerate(cuvinte):
            if nr_cuvinte is None or index < nr_cuvinte:
                if sp == 0:
                    if st.get("umbra"):
                        du.text((x + 2, y0 + (4 if st.get("umbra_tare") else 3)), cuv, font=f,
                                fill=(0, 0, 0, 215 if st.get("umbra_tare") else 165))
                    d.text((x, y0), cuv, font=f, fill=culoare)
                else:
                    xc = x
                    for ch_ in cuv:
                        if st.get("umbra"):
                            du.text((xc + 2, y0 + 3), ch_, font=f, fill=(0, 0, 0, 165))
                        d.text((xc, y0), ch_, font=f, fill=culoare)
                        xc += f.getlength(ch_) + sp
            x += latime(cuv, f, sp) + latime(" ", f, 0) + 2 * sp
            index += 1

    if umbrire:   # un „abur” întunecat, moale, doar în spatele textului
        abur = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        ImageDraw.Draw(abur).rounded_rectangle(
            [pad_x - marime * 0.45, pad_y - marime * 0.3, cw - pad_x + marime * 0.45, ch - pad_y + marime * 0.3],
            radius=int(marime * 0.6), fill=(0, 0, 0, 95))
        abur = abur.filter(ImageFilter.GaussianBlur(int(marime * 0.38)))
        strat = Image.alpha_composite(abur, strat)
    if st.get("umbra"):
        umbra = umbra.filter(ImageFilter.GaussianBlur(3 if st.get("umbra_tare") else 5))
        img = Image.alpha_composite(umbra, strat)
    else:
        img = strat
    if unghi:
        img = img.rotate(unghi, resample=Image.BICUBIC, expand=True)

    if st["aliniere"] == "centru":
        x_pos = (W - img.width) // 2
    else:
        x_pos = int(W * 0.08) - pad_x
    y_pos = int(H * st["y"] - img.height / 2)
    return img, x_pos, y_pos


# ---------------------------------------------------------------- card final
def card_final(nume_stil, dest: Path) -> Path:
    img = Image.new("RGB", (W, H), (0, 0, 0))      # negru simplu, fără copia mărită a ultimei poze
    nume = p.SETARI.get("nume_cabana", "").strip() or "Cabana"
    st_nume = nume_stil if nume_stil in STILURI_TEXT else "clasic_alb"
    t1, x1, y1 = deseneaza_text(nume, st_nume, int(STILURI_TEXT[st_nume]["marime"] * 1.25))
    img.paste(t1, (x1, int(H * 0.46 - t1.height / 2)), t1)
    t2, x2, _ = deseneaza_text("rezervări · link în bio", "minimal", 44)
    img.paste(t2, ((W - t2.width) // 2, int(H * 0.46 + t1.height / 2 + 10)), t2)
    img.save(dest, "JPEG", quality=94)
    return dest


# ---------------------------------------------------------------- montaj
def alege_muzica():
    if not MUZICA.exists():
        return None
    piese = [f for f in MUZICA.iterdir() if f.suffix.lower() in {".mp3", ".m4a", ".wav"}]
    return random.choice(piese) if piese else None


def monteaza(cadre, carduri, reteta, platforma, iesire: Path, prefix: str):
    """Construiește clipul după rețetă. carduri = [(text, primul_cadru, ultimul_cadru)].
    Întoarce (cale, durata, tranziții, ordinea cadrelor pentru jurnal)."""
    cadre = list(cadre)
    carduri = list(carduri)
    durate = plan_durate(cadre, platforma, reteta["ritm"])

    if reteta["final"] == "card":
        card = card_final(reteta["text"], LUCRU / f"{prefix}_card.jpg")
        cadre.append({"tip": "poza", "cadru": card})
        durate.append(2.2)
    elif reteta["final"] == "ultimul_cadru":
        durate[-1] += 0.6

    n = len(cadre)
    tranzitii = plan_tranzitii(n, durate)
    # durata totală între limitele platformei
    minim, maxim = DURATA_TOTALA[platforma]
    total_estimat = sum(durate) - sum(t for _, t in tranzitii)
    if total_estimat < minim or total_estimat > maxim:
        tinta = minim if total_estimat < minim else maxim
        f = (tinta + sum(t for _, t in tranzitii)) / sum(durate)
        durate = [round(d * f * FPS) / FPS for d in durate]

    segmente = [randeaza_segment(c, d, LUCRU / f"{prefix}_seg{i}.mp4") for i, (c, d) in enumerate(zip(cadre, durate))]

    starturi, t = [], 0.0
    for i in range(n):
        starturi.append(t)
        t += durate[i] - (tranzitii[i][1] if i < n - 1 else 0)
    total = round(t, 3)

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for s_ in segmente:
        cmd += ["-i", str(s_)]
    filtre = [f"[{i}:v]fps={FPS},settb=1/{FPS},format=yuv420p,setsar=1[s{i}]" for i in range(n)]
    acum, lung = "s0", durate[0]
    for i in range(1, n):
        tip, T = tranzitii[i - 1]
        iesit = f"x{i}"
        if tip:
            filtre.append(f"[{acum}][s{i}]xfade=transition={tip}:duration={T}:offset={lung - T:.3f},settb=1/{FPS}[{iesit}]")
            lung += durate[i] - T
        else:
            filtre.append(f"[{acum}][s{i}]concat=n=2:v=1:a=0,settb=1/{FPS}[{iesit}]")
            lung += durate[i]
        acum = iesit
    filtre.append(f"[{acum}]fade=t=out:st={total - 0.5:.3f}:d=0.5,format=yuv420p[g]")
    ultimul, idx = "g", n

    # textele, fiecare pe cadrele lui; apar și dispar scurt, ca textele puse direct în Instagram/TikTok
    stil = reteta["text"]
    texte = [t_ for t_, _, _ in carduri]
    marime = marime_comuna(texte, stil) if texte else 60
    if reteta["format_text"] != "o_linie" and texte:
        marime_hook = marime_comuna([texte[0]], stil, start=int(STILURI_TEXT[stil]["marime"] * 1.1))
    else:
        marime_hook = marime
    unghi = round(random.uniform(-3, 2), 1) if STILURI_TEXT[stil].get("rotire") else 0
    ultim_continut = n - 2 if reteta["final"] == "card" else n - 1
    for k, (text, i0, i1) in enumerate(carduri):
        i1 = min(i1, ultim_continut)
        if i0 > i1:
            continue
        tin = tranzitii[i0 - 1][1] if i0 > 0 else 0
        tout = tranzitii[i1][1] if i1 < n - 1 else 0
        a = 0.05 if i0 == 0 else starturi[i0] + tin * 0.5 + 0.06
        b = starturi[i1] + durate[i1] - tout * 0.5 - 0.05
        if b - a < 0.5:
            continue
        luminos = any(zona_luminoasa(cadre[i]["cadru"], stil) for i in range(i0, i1 + 1))
        img, x, y = deseneaza_text(text, stil, marime_hook if k == 0 else marime, unghi=unghi, umbrire=luminos)
        cale = LUCRU / f"{prefix}_text{k}.png"
        img.save(cale)
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(cale)]
        df = 0.35
        filtre.append(f"[{idx}:v]format=rgba,fade=t=in:st={a:.3f}:d={df}:alpha=1,"
                      f"fade=t=out:st={b - df:.3f}:d={df}:alpha=1[t{k}]")
        filtre.append(f"[{ultimul}][t{k}]overlay=x={x}:y={y}:enable='between(t,{a:.3f},{b:.3f})'[o{k}]")
        ultimul = f"o{k}"
        idx += 1

    filtre.append(f"[{ultimul}]format=yuv420p,{ETICHETA_CULORI}[final]")
    harti = ["-map", "[final]"]
    audio = []
    muzica = alege_muzica()
    if muzica:
        cmd += ["-stream_loop", "-1", "-i", str(muzica)]
        filtre.append(f"[{idx}:a]atrim=0:{total:.3f},afade=t=in:st=0:d=0.3,"
                      f"afade=t=out:st={total - 1.2:.3f}:d=1.2[a]")
        harti += ["-map", "[a]"]
        audio = ["-c:a", "aac", "-b:a", "160k"]

    cmd += ["-filter_complex", ";".join(filtre), *harti,
            "-c:v", "libx264", "-preset", "slow", "-crf", "17",
            "-maxrate", "18M", "-bufsize", "36M",
            "-x264-params", "aq-mode=3",
            "-profile:v", "high", "-level", "4.2",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-t", f"{total:.3f}",
            "-movflags", "+faststart", *audio, str(iesire)]
    ruleaza(cmd)
    return iesire, total, tranzitii, durate


# ---------------------------------------------------------------- Telegram
def split_descriere(descriere: str):
    parti = descriere.rsplit("\n\n", 1)
    if len(parti) == 2 and parti[1].lstrip().startswith("#"):
        return parti[0].strip(), parti[1].strip()
    return descriere.strip(), ""


def telegram_trimite(metoda, date=None, fisiere=None):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    r = requests.post(f"https://api.telegram.org/bot{token}/{metoda}",
                      data=date or {}, files=fisiere, timeout=300)
    if r.status_code != 200 or not r.json().get("ok"):
        raise RuntimeError(f"Eroare Telegram ({r.status_code}): {r.text[:300]}")
    return r.json()


LIMITA_TELEGRAM_MB = 45   # Telegram acceptă maximum 50 MB de la boți


def micsoreaza_pentru_telegram(video: Path) -> Path:
    """Dacă clipul trece de limită, îl recomprimă la un bitrate calculat ca să încapă."""
    mb = video.stat().st_size / 1_000_000
    if mb <= LIMITA_TELEGRAM_MB:
        return video
    durata, _ = info_video(video)
    kbps = int(LIMITA_TELEGRAM_MB * 8000 * 0.9 / max(durata, 1)) - 192
    log(f"! Clipul are {mb:.0f} MB, îl recomprim la ~{kbps} kbps ca să încapă pe Telegram.")
    mic = video.with_name(video.stem + "_tg.mp4")
    ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video),
             "-c:v", "libx264", "-preset", "medium", "-b:v", f"{kbps}k",
             "-maxrate", f"{kbps}k", "-bufsize", f"{kbps * 2}k", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(mic)])
    return mic


def trimite_pe_telegram(video: Path, descriere: str, eticheta: str):
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    video = micsoreaza_pentru_telegram(video)
    text, hashtaguri = split_descriere(descriere)
    if eticheta == ETICHETE["instagram"] and not stil_tiktok_activ():
        eticheta = "REEL (Instagram + TikTok)"
    telegram_trimite("sendMessage", {"chat_id": chat, "text": f"— {eticheta} —"})
    with video.open("rb") as f:
        telegram_trimite("sendVideo", {"chat_id": chat, "supports_streaming": "true"},
                         {"video": (video.name, f, "video/mp4")})
    telegram_trimite("sendMessage", {"chat_id": chat, "text": text})
    if hashtaguri:
        telegram_trimite("sendMessage", {"chat_id": chat, "text": hashtaguri})
    log(f"Trimis pe Telegram: {eticheta}.")


# ---------------------------------------------------------------- Instagram
def publica_reel(url_video, descriere):
    token = os.environ["IG_ACCESS_TOKEN"]
    cont = p.ig("GET", "me", token, fields="user_id,username")
    ig_id = cont["user_id"]
    log(f"Cont Instagram: @{cont.get('username')}")

    container = p.ig(
        "POST", f"{ig_id}/media", token,
        media_type="REELS", video_url=url_video, caption=descriere, share_to_feed="true",
    )["id"]
    for _ in range(72):
        stare = p.ig("GET", container, token, fields="status_code").get("status_code")
        if stare == "FINISHED":
            break
        if stare == "ERROR":
            raise RuntimeError("Instagram nu a putut procesa clipul.")
        time.sleep(5)
    else:
        raise RuntimeError("Clipul nu a fost procesat la timp.")
    return p.ig("POST", f"{ig_id}/media_publish", token, creation_id=container)["id"]


# ---------------------------------------------------------------- program
def produ_varianta(platforma, cadre, note, stamp, reteta):
    carduri = texte_reel(cadre, " ".join(note), platforma, reteta)
    texte = [t for t, _, _ in carduri]
    nota_desc = " ".join(note) + (f" Tema clipului: {reteta.get('tema')}." if reteta.get("tema") else "")
    descriere = descriere_reel(nota_desc.strip(), texte, platforma, reteta["concept"])
    sufix = "reel" if platforma == "instagram" else "tiktok"
    video, total, tranzitii, durate = monteaza(
        cadre, carduri, reteta, platforma, LUCRU / f"{stamp}_{sufix}.mp4", prefix=platforma)
    reteta = {**reteta, "texte": texte}

    log(f"\n===== {ETICHETE[platforma]} =====")
    log("Rețetă: " + ", ".join(f"{k}={v}" for k, v in reteta.items() if k != "texte"))
    log("Durate cadre (s): " + ", ".join(f"{d:.1f}" for d in durate))
    log("Tranziții: " + ", ".join(t or "tăietură" for t, _ in tranzitii))
    log("Texte pe ecran: " + " | ".join(f"[cadrele {a + 1}–{b + 1}] {t}" for t, a, b in carduri))
    log(f"----- DESCRIERE -----\n{descriere}\n---------------------")
    log(f"Clip creat: {video.name} ({total:.1f} s)")
    return video, descriere, reteta


def pregateste_candidati(candidati_drive, drive, de_la=0):
    rez = []
    for i, f in enumerate(candidati_drive, de_la):
        src = drive.descarca(f["id"], LUCRU / f"orig_{i}_{f['name']}".replace("/", "_"))
        if Path(f["name"]).suffix.lower() in EXT_VIDEO:
            durata, hdr = info_video(src)
            if durata < 1.0:
                log(f"! Clipul {f['name']} e prea scurt, îl sar.")
                continue
            w, h = dimensiuni_video(src)
            intreg = h > 0 and abs(w / h - W / H) < 0.02
            c, moment = cel_mai_bun_moment(src, i, durata, hdr, orizontal=not intreg)
            rez.append({"f": f, "tip": "video", "sursa": src, "cadru": c, "durata": durata, "hdr": hdr,
                        "ecran_intreg": intreg, "moment": moment,
                        "format": formatul(w, h), "mica": min(w, h) < LATIME_MINIMA})
        else:
            c = pregateste_poza(src, LUCRU / f"cadru_{i}.jpg")
            with Image.open(src) as im:
                w, h = ImageOps.exif_transpose(im).size
            rez.append({"f": f, "tip": "poza", "cadru": c, "original": src,
                        "format": formatul(w, h), "mica": min(w, h) < LATIME_MINIMA})
        rez[-1]["mic"] = miniatura(c, LUCRU / f"mic_{i}.jpg")
    return rez


def esantion(media):
    """Candidații pentru AI: cel mult 5 clipuri filmate (atrag mai mult decât pozele), restul poze."""
    media = random.sample(media, len(media))
    clipuri = [f for f in media if Path(f["name"]).suffix.lower() in EXT_VIDEO]
    poze = [f for f in media if f not in clipuri]
    alese = clipuri[:5] + poze[:MAX_CANDIDATI - min(5, len(clipuri))]
    alese += clipuri[5:5 + MAX_CANDIDATI - len(alese)]
    return random.sample(alese, len(alese))


def anunta(text):
    """Mesaj pe Telegram către proprietar. Nu oprește programul dacă nu merge."""
    if p.DOAR_TEST or p.SETARI.get("mod_reel") != "telegram":
        return
    try:
        telegram_trimite("sendMessage", {"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "text": text,
                                         "disable_web_page_preview": "true"})
    except Exception as e:
        log(f"! Nu am putut trimite anunțul pe Telegram ({type(e).__name__}).")


def anunt_final(trenduri, ramase):
    parti = []
    if trenduri.get("sunete"):
        parti.append("🎵 Sunete de încercat (verifică în aplicație că sunt încă în trend):\n"
                     + "\n".join(f"• {s['titlu']}\n  {s['sursa']}" for s in trenduri["sunete"]))
    if ramase < STOC_MINIM:
        parti.append(f"📷 Au mai rămas {ramase} poze și clipuri în folderul „{FOLDER_REELS}”, "
                     f"adică pentru cel mult {ramase // MAX_CADRE} reels. Adaugă altele, mai ales clipuri filmate vertical.")
    return "\n\n".join(parti)


def main():
    if PORNIT_DE_PROGRAM and deja_facut_azi():
        log("Reel-ul de azi a fost deja făcut de pornirea programată de mai devreme. Nu mai fac altul.")
        return
    mod = p.SETARI.get("mod_reel", "auto")
    drive = p.Drive()
    principal = os.environ["DRIVE_FOLDER_ID"].strip()
    id_reels = drive.subfolder(principal, FOLDER_REELS)
    id_postate = drive.subfolder(principal, p.FOLDER_POSTATE)

    fisiere = drive.listeaza(id_reels)
    media = [f for f in fisiere if Path(f["name"]).suffix.lower() in p.EXTENSII | EXT_VIDEO]
    if len(media) < MIN_CADRE:
        log(f"Sunt mai puțin de {MIN_CADRE} poze sau clipuri în „{FOLDER_REELS}”. Nu fac clipul acum.")
        anunta(f"📷 Nu am făcut reel azi: în folderul „{FOLDER_REELS}” sunt doar {len(media)} poze sau clipuri. Adaugă altele.")
        return
    LUCRU.mkdir(exist_ok=True)
    primii = esantion(media)
    candidati = pregateste_candidati(primii, drive)
    if not formate_folosibile([c for c in candidati if not c["mica"]], MAX_CADRE):
        id_uri = {f["id"] for f in primii}         # mai caut, ca să am destule cadre cu același format
        rest = [f for f in media if f["id"] not in id_uri]
        if rest:
            candidati += pregateste_candidati(esantion(rest), drive, de_la=len(primii))
    if len(candidati) < MIN_CADRE:
        log("Nu sunt destule cadre utilizabile. Nu fac clipul acum.")
        return

    trenduri = cauta_trenduri()
    reteta_ig = pune_trend(alege_reteta("instagram"), trenduri)
    candidati, reteta_ig["format"] = acelasi_format(candidati)
    cadre, tema = alege_cadrele_ai(candidati, reteta_ig)
    reteta_ig["tema"] = tema
    alese = [c["f"] for c in cadre]
    log("Poze și clipuri alese: " + ", ".join(f["name"] for f in alese))
    note = [x for x in (p.nota_pentru(f, fisiere, drive) for f in alese) if x]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")

    variante = []
    video, descriere, reteta_ig = produ_varianta("instagram", cadre, note, stamp, reteta_ig)
    variante.append(("instagram", video, descriere))
    retete = {"instagram": reteta_ig}
    if stil_tiktok_activ():
        reteta_tt = alege_reteta("tiktok", alte_retete=[reteta_ig])
        reteta_tt["tema"] = tema
        video_tt, descriere_tt, reteta_tt = produ_varianta("tiktok", cadre, note, stamp, reteta_tt)
        variante.append(("tiktok", video_tt, descriere_tt))
        retete["tiktok"] = reteta_tt

    if p.DOAR_TEST:
        log("Mod TEST: nu s-a salvat și nu s-a trimis nimic.")
        return

    salveaza_stiluri(retete)

    if mod == "telegram":
        for platforma, v, d in variante:
            trimite_pe_telegram(v, d, ETICHETE[platforma])
        for f in alese:
            try:
                drive.muta(f["id"], id_reels, id_postate)
            except Exception as e:
                log(f"! Nu am putut muta {f['name']} în „Postate”: {e}")
        p.adauga_in_istoric(variante[0][1].name, ",".join(f["id"] for f in alese), "telegram", variante[0][2])
        p.commit_si_push(f"Istoric reel: {variante[0][1].name}")
        final = anunt_final(trenduri, len(media) - len(alese))
        if final:
            anunta(final)
        return

    # manual și auto: doar varianta Instagram
    video, descriere = variante[0][1], variante[0][2]

    if mod == "manual":
        GATA.mkdir(exist_ok=True)
        (GATA / video.name).write_bytes(video.read_bytes())
        (GATA / (video.stem + "_descriere.txt")).write_text(descriere, encoding="utf-8")
        log(f"Salvat în repository, în „gata_de_postat”: {video.name} și descrierea.")
        p.commit_si_push(f"Reel pregătit manual: {video.name}")
        for f in alese:
            try:
                drive.muta(f["id"], id_reels, id_postate)
            except Exception as e:
                log(f"! Nu am putut muta {f['name']} în „Postate”: {e}")
        p.adauga_in_istoric(video.name, ",".join(f["id"] for f in alese), "manual", descriere)
        p.commit_si_push(f"Istoric reel: {video.name}")
        return

    dest = p.POSTATE / video.name
    dest.write_bytes(video.read_bytes())
    video = dest
    p.commit_si_push(f"Pregătire reel: {video.name}")
    repo = os.environ["GITHUB_REPOSITORY"]
    ramura = os.environ.get("GITHUB_REF_NAME", "main")
    url = f"https://raw.githubusercontent.com/{repo}/{ramura}/postate/{video.name}"

    try:
        media_id = publica_reel(url, descriere)
    except Exception as e:
        log(f"EȘEC: {e}")
        video.unlink()
        p.commit_si_push(f"Reel eșuat, pozele rămân în Drive: {video.name}")
        sys.exit(1)

    log(f"Reel publicat cu succes! ID: {media_id}")
    p.adauga_in_istoric(video.name, ",".join(f["id"] for f in alese), media_id, descriere)
    p.commit_si_push(f"Reel postat pe Instagram: {video.name}")
    for f in alese:
        try:
            drive.muta(f["id"], id_reels, id_postate)
        except Exception as e:
            log(f"! Nu am putut muta {f['name']} în „Postate”: {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        anunta(f"⚠️ Reel-ul de azi nu a ieșit ({type(e).__name__}). "
               "Detaliile sunt în GitHub, la Actions → Reel Instagram.")
        raise
