"""
Reel automat din pozele și clipurile puse în folderul „Reels” din Google Drive.

Fiecare clip e editat altfel. La fiecare rulare programul alege o „rețetă” nouă:
  - conceptul textelor (POV, poveste, motive, întrebare, momentele zilei, poetic, minimal)
  - ritmul tăieturilor (constant, accelerat, cu un cadru care „respiră”, hook rapid)
  - tranzițiile (tăieturi sec, dizolvări, whip cu blur, mix)
  - mișcarea camerei (zoom lent, panoramare, înclinare, mixt)
  - culoarea (auriu cald, film moale, natural, cinematic, seară caldă)
  - fontul și așezarea textului (serif elegant, editorial, scris de mână, cutie TikTok, minimal, condensat)
  - animația textului (fade, alunecare, cuvânt cu cuvânt)
  - finalul (card cu numele cabanei, îndemn pe ultimul cadru, fără card)
Ultimele rețete se țin minte în stiluri_folosite.json, ca să nu se repete.

Variante:
  - Instagram (implicit)
  - TikTok (opțional, "stil_tiktok": true în setari.json): ritm mai rapid, hook în primul cadru,
    descriere scurtă. Primește altă rețetă decât varianta Instagram.

Mod (setari.json, "mod_reel"):
  - "telegram": trimite clipurile, descrierile și hashtag-urile pe Telegram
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
FOLDER_REELS = "Reels"
MIN_CADRE, MAX_CADRE, MAX_CANDIDATI = 3, 5, 10
FPS = 30
W, H = 1080, 1920
FACTOR_ZOOM = 3            # pozele se măresc de 3 ori înainte de mișcare -> fără tremur
EXT_VIDEO = {".mp4", ".mov", ".m4v"}
MODEL_REZERVA = "claude-haiku-5-5"

# fonturile se descarcă de workflow în ~/fonturi; se pot pune și în folderul „fonturi” din repository
DIRECTOARE_FONTURI = [Path(os.environ.get("FONTURI_DIR", Path.home() / "fonturi")), ROOT / "fonturi"]
FONT_REZERVA = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

ETICHETE = {"instagram": "INSTAGRAM Reel", "tiktok": "TIKTOK"}
SECUNDE_BAZA = {"instagram": 3.2, "tiktok": 1.7}
DURATA_TOTALA = {"instagram": (14.0, 19.0), "tiktok": (8.0, 12.0)}   # secunde, minim și maxim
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
RITMURI = ["constant", "accelerat", "respiratie", "hook_rapid"]
TRANZITII = ["taieturi", "dizolvari", "whip", "mix_uman"]
MISCARI = ["lin", "panoramic", "mixt"]
CULORI = {
    "auriu_cald": "colorbalance=rs=0.04:gs=0.01:bs=-0.05:rm=0.05:gm=0.01:bm=-0.05:rh=0.03:bh=-0.03,"
                  "eq=contrast=1.05:saturation=1.10:gamma=1.02",
    "film_moale": "curves=all='0/0.05 0.5/0.52 1/0.95',colorbalance=rs=0.02:bs=0.03:rh=0.03:bh=-0.02,"
                  "eq=saturation=0.86:contrast=0.97",
    "natural_clar": "eq=contrast=1.07:saturation=1.08:brightness=0.01,unsharp=5:5:0.4",
    "cinematic": "colorbalance=rs=-0.04:gs=0.0:bs=0.05:rh=0.05:gh=0.01:bh=-0.04,"
                 "eq=contrast=1.09:saturation=0.94",
    "seara_calda": "colorbalance=rm=0.06:gm=0.02:bm=-0.06:rh=0.04:bh=-0.05,"
                   "eq=contrast=1.04:saturation=1.0:gamma=0.97",
}
CULORI_CU_GRANULATIE = {}   # granulația „mânca” din calitate și producea pătrățele după compresia Instagram
CULORI_CU_VINIETA = {"cinematic", "seara_calda", "film_moale"}

STILURI_TEXT = {
    "serif_elegant": dict(fonturi=["PlayfairDisplay-Italic[wght].ttf", "DMSerifDisplay-Italic.ttf"], greutate=500,
                          marime=68, culoare=(255, 255, 255), litere="normal", spatiere=0,
                          aliniere="centru", y=0.50, umbra=True),
    "editorial": dict(fonturi=["Montserrat[wght].ttf"], greutate=600, marime=46, culoare=(250, 243, 232),
                      litere="mari", spatiere=6, aliniere="stanga", y=0.76, umbra=True, linie=True),
    "scris_mana": dict(fonturi=["Caveat[wght].ttf"], greutate=700, marime=92, culoare=(255, 248, 236),
                       litere="normal", spatiere=0, aliniere="centru", y=0.66, umbra=True, rotire=True),
    "cutie_tiktok": dict(fonturi=["Poppins-SemiBold.ttf", "Montserrat[wght].ttf"], greutate=600, marime=50,
                         culoare=(20, 20, 20), litere="normal", spatiere=0, aliniere="centru", y=0.30,
                         umbra=False, cutie=(255, 255, 255, 238)),
    "minimal": dict(fonturi=["Poppins-Light.ttf"], greutate=300, marime=62, culoare=(255, 255, 255),
                    litere="mici", spatiere=1, aliniere="centru", y=0.82, umbra=True),
    "condensat": dict(fonturi=["BebasNeue-Regular.ttf", "Oswald[wght].ttf"], greutate=600, marime=96,
                      culoare=(255, 255, 255), litere="mari", spatiere=3, aliniere="centru", y=0.47, umbra=True),
}
ANIMATII = ["fade", "alunecare", "cuvinte"]
ORDINI = {   # ordinea cadrelor de DUPĂ cadrul de deschidere
    "clasic": "exterior sau priveliște, apoi interior, apoi detalii, iar la final o imagine de atmosferă",
    "dezvaluire": "un detaliu de aproape (o textură, o cană, o lumină), apoi interiorul, "
                  "iar la final o imagine largă, ca o dezvăluire",
    "interior_intai": "dinăuntru (living, șemineu, dormitor), apoi spre terasă și natură",
    "zi_spre_seara": "după lumină: de la lumina zilei spre lumina caldă de seară",
}
FINALURI = ["card", "ultimul_cadru", "fara"]

PREFERINTE = {   # ponderi pe platformă (mai mare = mai des)
    "instagram": {
        "ritm": {"constant": 3, "accelerat": 1, "respiratie": 3, "hook_rapid": 0},
        "tranzitii": {"taieturi": 2, "dizolvari": 3, "whip": 0, "mix_uman": 3},
        "text": {"serif_elegant": 3, "editorial": 3, "scris_mana": 2, "cutie_tiktok": 1, "minimal": 3, "condensat": 2},
    },
    "tiktok": {
        "ritm": {"constant": 1, "accelerat": 3, "respiratie": 1, "hook_rapid": 3},
        "tranzitii": {"taieturi": 3, "dizolvari": 1, "whip": 3, "mix_uman": 2},
        "text": {"serif_elegant": 1, "editorial": 1, "scris_mana": 2, "cutie_tiktok": 3, "minimal": 2, "condensat": 3},
    },
}
UNGHIURI = [
    "liniște și deconectare de la oraș",
    "un weekend romantic în doi",
    "vacanță cu familia și copiii",
    "escapadă cu prietenii",
    "weekend de iarnă, cu căldură și șemineu",
    "relaxare totală, cu terasă și natură",
    "sejur de lucru sau de recuperare, departe de agitație",
    "aventură și explorare în zonă",
]


def log(mesaj):
    print(mesaj, flush=True)


def stil_tiktok_activ():
    return bool(p.SETARI.get("stil_tiktok", False))


def stiluri_recente():
    try:
        return json.loads(ISTORIC_STILURI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def salveaza_stiluri(retete):
    lista = stiluri_recente()
    lista.append({"data": datetime.datetime.now().isoformat(timespec="minutes"), **retete})
    ISTORIC_STILURI.write_text(json.dumps(lista[-12:], ensure_ascii=False, indent=1), encoding="utf-8")


def alege(optiuni, evitate=(), ponderi=None):
    """Alege la întâmplare (cu ponderi), evitând valorile folosite recent."""
    optiuni = list(optiuni)
    if ponderi:   # opțiunile cu pondere 0 sunt dezactivate
        optiuni = [o for o in optiuni if ponderi.get(o, 1) > 0] or optiuni
    libere = [o for o in optiuni if o not in evitate] or optiuni
    greutati = [max((ponderi or {}).get(o, 1), 0.001) for o in libere]
    return random.choices(libere, weights=greutati, k=1)[0]


def alege_reteta(platforma, alte_retete=()):
    """O rețetă nouă, diferită de ultimele 2 clipuri de pe aceeași platformă și de cealaltă variantă de azi."""
    recente = [r[platforma] for r in stiluri_recente()[-2:] if platforma in r]
    recente += list(alte_retete)
    evitate = lambda cheie: {r.get(cheie) for r in recente}
    pref = PREFERINTE[platforma]
    r = {
        "concept": alege(CONCEPTE, evitate("concept")),
        "hook": alege(HOOKURI, {r_.get("hook") for r_ in [r[platforma] for r in stiluri_recente()[-4:] if platforma in r]}
                      | evitate("hook")),
        "ritm": alege(RITMURI, evitate("ritm"), pref["ritm"]),
        "tranzitii": alege(TRANZITII, evitate("tranzitii"), pref["tranzitii"]),
        "miscare": alege(MISCARI, evitate("miscare")),
        "culoare": alege(CULORI, evitate("culoare")),
        "text": alege(STILURI_TEXT, evitate("text"), pref["text"]),
        "animatie": alege(ANIMATII, evitate("animatie")),
        "ordine": alege(ORDINI, evitate("ordine")),
        "final": alege(FINALURI, evitate("final")),
    }
    if r["text"] == "minimal" and r["animatie"] == "cuvinte":
        r["animatie"] = "alunecare"
    return r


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


def alege_cadrele_ai(candidati, reteta):
    """AI-ul alege 5 cadre. Primul e cadrul de deschidere: cel mai frumos, care oprește scroll-ul."""
    text = (
        f"Ai {len(candidati)} cadre (poze sau capturi din clipuri video) pentru un Reel al unei cabane A-frame. "
        "Alege exact 5 (sau toate, dacă sunt mai puține de 5): bine luminate, clare, atractive, fără cadre aproape identice. "
        "Dacă există clipuri video, include cel puțin unul.\n"
        "REGULA CEA MAI IMPORTANTĂ: primul cadru e cel care apare primul pe ecran și decide dacă omul "
        "rămâne să vadă restul. Alege pentru el cadrul CEL MAI SPECTACULOS VIZUAL: lumină frumoasă "
        "(apus, ora de aur, lumini calde aprinse seara), cabana A-frame văzută întreagă, o priveliște largă "
        "sau șemineul aprins. Compoziție clară, cu un subiect evident, care arată bine și pe ecranul mic al telefonului. "
        "NU alege pentru deschidere un detaliu banal, o cameră goală, o poză întunecată sau neclară.\n"
        f"După el, ordonează celelalte cadre astfel: {ORDINI[reteta['ordine']]}.\n"
        'Răspunde DOAR cu JSON, fără alt text: {"deschidere": numărul cadrului de deschidere, '
        '"motiv": "de ce acesta, în câteva cuvinte", "ordine": [numerele celor 5 cadre, primul fiind cel de deschidere]}'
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
            if date.get("motiv"):
                log(f"Cadru de deschidere: {ordine[0]['f']['name']} ({date['motiv']})")
            return ordine[:MAX_CADRE]
    except (TypeError, ValueError, KeyError):
        pass
    log("! AI-ul nu a ales cadrele. Pun primul cadrul cu cel mai bun scor vizual, restul la întâmplare.")
    sortate = sorted(candidati, key=lambda c: scor_vizual(c["mic"]), reverse=True)
    rest = sortate[1:MAX_CADRE]
    random.shuffle(rest)
    return [sortate[0]] + rest


def texte_recente(n=3):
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


def texte_pe_cadre(cadre, note_text, platforma, reteta):
    """Câte un text pentru fiecare cadru, în vocea conceptului ales și potrivit cu ce se vede în cadru.
    Primul cadru are mereu un hook în formatul ales; ultimul are mereu text; cel mult un cadru fără text."""
    n = len(cadre)
    stil = STILURI_TEXT[reteta["text"]]
    hook_cum, hook_ex, hook_rezerva = HOOKURI[reteta.get("hook", "pov")]
    lungime = "1 până la 3 cuvinte" if reteta["concept"] == "minimal" else (
        "2 până la 5 cuvinte" if platforma == "tiktok" or stil["marime"] >= 90 else "3 până la 7 cuvinte")
    reguli = [
        "CADRUL 1 = HOOK. E primul lucru pe care îl vede omul care dă scroll și trebuie să-l oprească. "
        f"Format obligatoriu: {hook_cum} Exemplu de format (NU îl copia): „{hook_ex}”. "
        "Leagă-l de ce se vede în cadrul 1 și de cabană. Maximum 9 cuvinte. Trebuie să fie concret și "
        "să trezească o emoție sau curiozitate, nu o descriere banală a pozei "
        "(GREȘIT: „Bucătărie cu cărămidă”, „Numărul 1 te prinde din prima”).",
        f"CADRELE 2–{n}: CONCEPT: {CONCEPTE[reteta['concept']]}",
        f"Pentru cadrele 2–{n} scrie câte un text de {lungime}, în română cu diacritice, în vocea conceptului.",
        "Fiecare text se leagă de ce se vede în ACEL cadru (patul → odihnă, terasa → dimineți afară etc.).",
        "Scrie ca un om care își iubește cabana, natural, nu ca o reclamă. Fără clișee "
        "(„oază de liniște”, „experiență de neuitat”, „te așteaptă”).",
        f"Cel mult UN cadru dintre 2 și {n - 1} poate rămâne fără text (\"\"). Cadrul 1 și cadrul {n} au mereu text.",
        "Fără emoji, fără punct final. Nu folosi ghilimele drepte (\") în interiorul textelor.",
        "Folosește doar informații adevărate despre cabană: " + p.SETARI.get("despre_cabana", "")
        + ". Locație: " + p.SETARI.get("locatie", "") + ".",
    ]
    if reteta["final"] == "ultimul_cadru":
        reguli.append(f"Textul de pe cadrul {n} e o invitație scurtă și caldă la rezervare.")
    recente = texte_recente()
    if recente:
        reguli.append("Nu repeta aceste texte folosite recent: " + " | ".join(recente[:15]))

    imagini = []
    for i, c in enumerate(cadre, 1):
        imagini.append({"type": "text", "text": f"Cadrul {i}:"})
        imagini.append(imagine_b64(c["mic"]))
    baza = ("Scrii textele de pe ecran pentru un Reel cu o cabană A-frame de închiriat.\n"
            + "\n".join("- " + r_ for r_ in reguli)
            + "\nNote de la proprietar: " + (note_text or "(niciuna)"))

    lista = citeste_texte(ai(imagini + [{"type": "text", "text": baza +
        f'\nRăspunde DOAR cu JSON: {{"texte": [{n} texte, în ordinea cadrelor]}}'}]), n)
    if lista is None:
        log("! Textele nu au venit în format JSON. Le cer încă o dată, rând cu rând.")
        lista = citeste_texte(ai(imagini + [{"type": "text", "text": baza +
            f"\nRăspunde cu exact {n} rânduri, fără alt text, în forma:\n1: text\n2: text\n…\n"
            "Pentru un cadru fără text scrie doar numărul și două puncte."}]), n)
    if lista is None:
        log("! AI-ul nu a dat textele. Pun pe primul cadru un hook de rezervă.")
        lista = [""] * n

    lista = (lista + [""] * n)[:n]
    texte = [curata_text(t, 12 if i == 0 else 9) for i, t in enumerate(lista)]
    if not texte[0]:
        texte[0] = hook_rezerva
        log(f"! Hook-ul AI lipsea; folosesc hook-ul de rezervă: {hook_rezerva}")
    if n > 1 and not texte[-1] and reteta["final"] == "ultimul_cadru":
        texte[-1] = "Rezervă-ți weekendul, link în bio"
    return texte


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


def video_orizontal(cale: Path) -> bool:
    """True dacă clipul se vede orizontal (lat), după rotirea salvată de telefon."""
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
        return w > h * 1.1
    except (ValueError, TypeError):
        return False


# clip orizontal: tot cadrul, întreg, peste o copie a lui estompată (fără să fie mărit și tăiat)
FILTRU_ORIZONTAL = (f"split[vo_f][vo_b];[vo_b]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                    f"gblur=sigma=32,eq=brightness=-0.10:saturation=0.9[vo_bb];"
                    f"[vo_f]scale={W}:-2:flags=lanczos[vo_ff];[vo_bb][vo_ff]overlay=(W-w)/2:(H-h)/2")
FILTRU_VERTICAL = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}"


def filtru_hdr(hdr):
    if not hdr:
        return ""
    return ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def pregateste_poza(sursa: Path, dest: Path) -> Path:
    img = ImageOps.exif_transpose(Image.open(sursa)).convert("RGB")
    if img.width / img.height >= 0.9:
        # poză orizontală sau pătrată: o arătăm întreagă, nu tăiată și mărită
        fundal = ImageOps.fit(img, (W // 4, H // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(9))
        fundal = Image.blend(fundal, Image.new("RGB", fundal.size, (0, 0, 0)), 0.30).resize((W, H), Image.BICUBIC)
        fata = img.resize((W, round(img.height * W / img.width)), Image.LANCZOS)
        fundal.paste(fata, (0, (H - fata.height) // 2))
        img = fundal
    else:
        img = ImageOps.fit(img, (W, H), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=0.5, preserve_tone=True)   # doar luminozitatea, culorile rămân
    img.save(dest, "JPEG", quality=94)
    return dest


def captura_video(sursa: Path, dest: Path, durata: float, hdr: bool, orizontal=False) -> Path:
    t = min(1.5, max(0.0, durata / 2))
    ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(sursa),
             "-frames:v", "1", "-filter_complex",
             filtru_hdr(hdr) + (FILTRU_ORIZONTAL if orizontal else FILTRU_VERTICAL),
             "-q:v", "2", str(dest)])
    return dest


def miniatura(sursa: Path, dest: Path) -> Path:
    im = Image.open(sursa)
    im.thumbnail((512, 512))
    im.convert("RGB").save(dest, "JPEG", quality=80)
    return dest


# ---------------------------------------------------------------- planul de montaj
def plan_durate(n, platforma, ritm):
    b = SECUNDE_BAZA[platforma]
    lent = platforma == "instagram"
    if ritm == "accelerat":
        d = [b * ((1.2 - 0.35 * i / max(1, n - 1)) if lent else (1.35 - 0.65 * i / max(1, n - 1))) for i in range(n)]
    elif ritm == "respiratie":
        erou = random.choice([n - 1, n // 2])
        d = [b * ((1.45 if i == erou else 0.9) if lent else (1.8 if i == erou else 0.8)) for i in range(n)]
    elif ritm == "hook_rapid":
        d = [b * (0.55 if i < 2 else 1.1) for i in range(n)]
    else:
        d = [b] * n
    minim = 0.75 if platforma == "tiktok" else 2.3
    # mici variații, ca la montajul făcut de mână; rotunjite la cadru întreg
    return [max(minim, round(x * random.uniform(0.92, 1.08) * FPS) / FPS) for x in d]


def plan_tranzitii(n, familie, durate, lent=False):
    """Lista de tranziții dintre cadre: (tip, secunde); tip None = tăietură sec."""
    k_ = 1.5 if lent else 1.0   # la Reel, dizolvările durează mai mult
    t = []
    for i in range(n - 1):
        maxim = min(durate[i], durate[i + 1]) * 0.4
        if familie == "taieturi":
            t.append((None, 0))
        elif familie == "dizolvari":
            t.append(("fade", min(maxim, random.uniform(0.4, 0.6) * k_)))
        elif familie == "whip":
            if i % 2 == 0 or random.random() < 0.4:
                t.append((random.choice(["hblur", "smoothleft", "smoothup", "slideleft", "zoomin"]), min(maxim, 0.24)))
            else:
                t.append((None, 0))
        else:  # mix_uman: mai ales tăieturi, câte o dizolvare, câte un „flash”
            t.append((None, 0))
    if familie == "taieturi" and n > 2 and random.random() < 0.5:
        k = random.randrange(n - 1)
        t[k] = ("fade", min(0.35, min(durate[k], durate[k + 1]) * 0.4))
    if familie == "mix_uman" and n > 1:
        k = random.randrange(n - 1)
        t[k] = ("fade", min(0.45 * k_, min(durate[k], durate[k + 1]) * 0.4))
        if n > 2 and random.random() < 0.6:
            j = random.choice([x for x in range(n - 1) if x != k])
            t[j] = ("fadewhite", min(0.2 * k_, min(durate[j], durate[j + 1]) * 0.4))
    return [(tip, round(s, 3)) for tip, s in t]


def plan_miscari(n, stil):
    lin = ["push_in", "pull_out"]
    pan = ["pan_dreapta", "pan_stanga", "tilt_sus", "tilt_jos"]
    toate = lin + pan + ["drift"]
    sursa = {"lin": lin + ["drift"], "panoramic": pan + ["push_in"], "mixt": toate}[stil]
    rez = []
    for _ in range(n):
        alegeri = [m for m in sursa if not rez or m != rez[-1]] or sursa
        rez.append(random.choice(alegeri))
    return rez


def expresii_miscare(miscare, N):
    """Expresii zoompan. E = ease-in-out, eo = ease-out, ca mișcarea unei camere ținute de un om pe slider."""
    p_ = f"(on/{N})"
    E = f"((1-cos(PI*{p_}))/2)"
    eo = f"(1-pow(1-{p_},2))"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    A = round(random.uniform(0.03, 0.055), 3)
    Z = round(random.uniform(1.05, 1.07), 3)
    parte = f"(0.12+0.76*{E})"
    if miscare == "push_in":
        return f"1+{A}*{eo}", cx, cy
    if miscare == "pull_out":
        return f"1+{A}*(1-{eo})", cx, cy
    if miscare == "pan_dreapta":
        return f"{Z}", f"(iw-iw/zoom)*{parte}", cy
    if miscare == "pan_stanga":
        return f"{Z}", f"(iw-iw/zoom)*(1-{parte})", cy
    if miscare == "tilt_sus":
        return f"{Z}", cx, f"(ih-ih/zoom)*(1-{parte})"
    if miscare == "tilt_jos":
        return f"{Z}", cx, f"(ih-ih/zoom)*{parte}"
    return f"1.02+0.025*{p_}", f"iw/2-(iw/zoom/2)+iw*0.008*{E}", cy   # drift


# cadrul de deschidere: culori un pic mai vii și o strălucire moale (bloom), ca la un edit de film
FILTRU_DESCHIDERE = ("eq=saturation=1.12:contrast=1.06:brightness=0.01,format=gbrp,split[a][b];"
                     "[b]gblur=sigma=38[bb];[a][bb]blend=all_mode=screen:all_opacity=0.16,format=yuv420p")


def randeaza_segment(cadru, miscare, durata, dest: Path, deschidere=False) -> Path:
    N = max(2, int(round(durata * FPS)))
    comun = ["-c:v", "libx264", "-preset", "fast", "-crf", "12", "-pix_fmt", "yuv420p", "-an"]
    if cadru["tip"] == "video":
        src_durata, hdr = cadru["durata"], cadru["hdr"]
        start = 1.0 if src_durata >= durata + 1.2 else max(0.0, (src_durata - durata) / 2)
        incadrare = FILTRU_ORIZONTAL if cadru.get("orizontal") else FILTRU_VERTICAL
        vf = (filtru_hdr(hdr) + f"fps={FPS}," + incadrare + ","
              f"setsar=1,tpad=stop_mode=clone:stop_duration={durata + 1},format=yuv420p")
        if deschidere:
            vf += "," + FILTRU_DESCHIDERE
        ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}",
                 "-i", str(cadru["sursa"]), "-filter_complex", vf, "-frames:v", str(N), *comun, str(dest)])
        return dest
    if deschidere:   # dezvăluire: pornește apropiat și se deschide lin, încetinind spre final
        eo = f"(1-pow(1-on/{N},3))"
        z, x, y = f"1+0.07*(1-{eo})", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    else:
        z, x, y = expresii_miscare(miscare, N)
    vf = (f"scale={W * FACTOR_ZOOM}:{H * FACTOR_ZOOM}:flags=lanczos,setsar=1,"
          f"zoompan=z='{z}':x='{x}':y='{y}':d={N}:s={W}x{H}:fps={FPS},format=yuv420p")
    if deschidere:
        vf += "," + FILTRU_DESCHIDERE
    ruleaza(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(cadru["cadru"]),
             "-filter_complex", vf, "-frames:v", str(N), *comun, str(dest)])
    return dest


def lumina_calda(dest: Path) -> Path:
    """O „scăpare de lumină” caldă, moale, care trece peste cadrul de deschidere (ca la filmul analogic)."""
    mic = Image.new("RGBA", (W // 4, H // 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(mic)
    culoare = random.choice([(255, 170, 90), (255, 196, 120), (255, 150, 110)])
    cx, cy = random.choice([(0, H // 16), (W // 4, H // 10), (0, H // 6)])
    for raza, alfa in [(170, 40), (120, 70), (75, 110)]:
        d.ellipse([cx - raza, cy - raza * 1.4, cx + raza, cy + raza * 1.4], fill=culoare + (alfa,))
    mic = mic.filter(ImageFilter.GaussianBlur(28))
    mic.resize((W, H), Image.BICUBIC).save(dest)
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
                        du.text((x + 2, y0 + 3), cuv, font=f, fill=(0, 0, 0, 165))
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
        umbra = umbra.filter(ImageFilter.GaussianBlur(5))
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
def card_final(ultimul_cadru: Path, nume_stil, dest: Path) -> Path:
    img = Image.open(ultimul_cadru).convert("RGB").filter(ImageFilter.GaussianBlur(22))
    img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), 0.55)
    nume = p.SETARI.get("nume_cabana", "").strip() or "Cabana"
    st_nume = nume_stil if nume_stil != "cutie_tiktok" else "serif_elegant"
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


def monteaza(cadre, texte, reteta, platforma, iesire: Path, prefix: str):
    """Construiește clipul după rețetă. Întoarce (cale, durata)."""
    cadre = list(cadre)
    texte = list(texte)
    miscari = plan_miscari(len(cadre), reteta["miscare"])
    durate = plan_durate(len(cadre), platforma, reteta["ritm"])
    miscari[0] = "deschidere"
    durate[0] = max(durate[0], round(SECUNDE_BAZA[platforma] * 1.15 * FPS) / FPS)   # timp să citești hook-ul

    if reteta["final"] == "card":
        card = card_final(cadre[-1]["cadru"], reteta["text"], LUCRU / f"{prefix}_card.jpg")
        cadre.append({"tip": "poza", "cadru": card})
        texte.append("")
        miscari.append("push_in")
        durate.append(2.4 if platforma == "instagram" else 1.3)
    elif reteta["final"] == "ultimul_cadru":
        durate[-1] += 0.8 if platforma == "instagram" else 0.6

    n = len(cadre)
    tranzitii = plan_tranzitii(n, reteta["tranzitii"], durate, lent=platforma == "instagram")
    if reteta["final"] == "card":
        tranzitii[-1] = (random.choice(["fadeblack", "fade"]), 0.45)
    # durata totală între limitele platformei (tranzițiile suprapun cadrele și scurtează clipul)
    minim, maxim = DURATA_TOTALA[platforma]
    total_estimat = sum(durate) - sum(t for _, t in tranzitii)
    if total_estimat < minim or total_estimat > maxim:
        tinta = minim if total_estimat < minim else maxim
        f = (tinta + sum(t for _, t in tranzitii)) / sum(durate)
        durate = [round(d * f * FPS) / FPS for d in durate]

    segmente = [randeaza_segment(c, m, d, LUCRU / f"{prefix}_seg{i}.mp4", deschidere=(i == 0))
                for i, (c, m, d) in enumerate(zip(cadre, miscari, durate))]

    # momentul la care începe fiecare cadru pe linia de timp finală
    starturi, t = [], 0.0
    for i in range(n):
        starturi.append(t)
        t += durate[i] - (tranzitii[i][1] if i < n - 1 else 0)
    total = round(t, 3)

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for s in segmente:
        cmd += ["-i", str(s)]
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

    culoare = CULORI[reteta["culoare"]]
    extra = ""
    if reteta["culoare"] in CULORI_CU_VINIETA:
        extra += ",vignette=angle=PI/5"
    if reteta["culoare"] in CULORI_CU_GRANULATIE:
        extra += f",noise=alls={CULORI_CU_GRANULATIE[reteta['culoare']]}:allf=t"
    lent = platforma == "instagram"
    iesire_f = 0.8 if lent else 0.45
    intrare = ""   # fără fade de la negru: primul cadru trebuie să se vadă din prima secundă
    filtre.append(f"[{acum}]{culoare}{extra}{intrare},fade=t=out:st={total - iesire_f:.3f}:d={iesire_f},format=yuv420p[g]")

    ultimul = "g"
    idx = n
    # lumina caldă care trece încet peste cadrul de deschidere, în primele ~2 secunde
    sfarsit_lumina = min(2.2, durate[0] - 0.2)
    cale_lumina = lumina_calda(LUCRU / f"{prefix}_lumina.png")
    cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(cale_lumina)]
    filtre.append(f"[{idx}:v]format=rgba,fade=t=in:st=0:d=0.4:alpha=1,"
                  f"fade=t=out:st={sfarsit_lumina - 0.9:.3f}:d=0.9:alpha=1[lum]")
    directie = random.choice([1, -1])
    filtre.append(f"[g][lum]overlay=x='{directie}*(-120+110*t)':y=0:eval=frame:"
                  f"enable='lt(t,{sfarsit_lumina:.3f})'[gl]")
    ultimul = "gl"
    idx += 1

    # textele: fiecare stă doar pe cadrul lui
    marime = marime_comuna([x for x in texte[1:] if x], reteta["text"]) if any(texte[1:]) else 60
    # hook-ul de pe primul cadru: cu ~15% mai mare decât restul textelor
    marime_hook = marime_comuna([texte[0]], reteta["text"],
                                start=int(STILURI_TEXT[reteta["text"]]["marime"] * 1.15)) if texte[0] else marime
    rotiri = STILURI_TEXT[reteta["text"]].get("rotire")
    straturi = []
    for i, text in enumerate(texte):
        if not text:
            continue
        intrare_t = tranzitii[i - 1][1] if i > 0 else 0
        iesire_t = tranzitii[i][1] if i < n - 1 else 0
        a = starturi[i] + intrare_t * 0.5 + 0.12
        b = starturi[i] + durate[i] - iesire_t * 0.5 - 0.08
        if b - a < 0.5:
            continue
        luminos = zona_luminoasa(cadre[i]["cadru"], reteta["text"])
        unghi = round(random.uniform(-4, 2), 1) if rotiri else 0
        if i == 0:   # hook: apare aproape imediat, întreg, ca să fie citit din prima secundă
            img, x, y = deseneaza_text(text, reteta["text"], marime_hook, unghi=unghi, umbrire=luminos)
            straturi.append((img, x, y, 0.15, b, True, True, "hook"))
            continue
        if reteta["animatie"] == "cuvinte" and len(text.split()) > 1:
            k = len(text.split())
            pas = min(0.42 if lent else 0.28, (b - a) * 0.45 / k)
            for j in range(1, k + 1):
                img, x, y = deseneaza_text(text, reteta["text"], marime, nr_cuvinte=j, unghi=unghi,
                                           umbrire=luminos)
                s = a + (j - 1) * pas
                e = a + j * pas if j < k else b
                straturi.append((img, x, y, s, e, j == 1, j == k, "fix"))
        else:
            img, x, y = deseneaza_text(text, reteta["text"], marime, unghi=unghi, umbrire=luminos)
            straturi.append((img, x, y, a, b, True, True, reteta["animatie"]))

    for k, (img, x, y, s, e, fade_in, fade_out, anim) in enumerate(straturi):
        cale = LUCRU / f"{prefix}_text{k}.png"
        img.save(cale)
        cmd += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(cale)]
        f_ = ["format=rgba"]
        df = round(min(0.5 if lent else 0.3, max(0.12, (e - s) / 4)), 3) if (fade_in and fade_out) else (0.4 if lent else 0.25)
        df_in = 0.2 if anim == "hook" else df
        if fade_in:
            f_.append(f"fade=t=in:st={s:.3f}:d={df_in}:alpha=1")
        if fade_out:
            f_.append(f"fade=t=out:st={e - df:.3f}:d={df}:alpha=1")
        filtre.append(f"[{idx}:v]{','.join(f_)}[t{k}]")
        if anim == "alunecare":
            ta = 0.8 if lent else 0.5
            y_expr = f"{y}+if(lt(t,{s:.3f}+{ta}),36*pow(1-max(0,t-{s:.3f})/{ta},2),0)"
        else:
            y_expr = str(y)
        filtre.append(f"[{ultimul}][t{k}]overlay=x={x}:y='{y_expr}':eval=frame:"
                      f"enable='between(t,{s:.3f},{e:.3f})'[o{k}]")
        ultimul = f"o{k}"
        idx += 1

    harti = ["-map", f"[{ultimul}]"]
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
            "-x264-params", "aq-mode=3",          # mai mulți biți pe zonele plate și întunecate (cer, umbre)
            "-profile:v", "high", "-level", "4.2",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-t", f"{total:.3f}",
            "-movflags", "+faststart", *audio, str(iesire)]
    ruleaza(cmd)
    return iesire, total, miscari, tranzitii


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
    texte = texte_pe_cadre(cadre, " ".join(note), platforma, reteta)
    cu_text = [t for t in texte if t]
    descriere = descriere_reel(" ".join(note), cu_text, platforma, reteta["concept"])
    sufix = "reel" if platforma == "instagram" else "tiktok"
    video, total, miscari, tranzitii = monteaza(
        cadre, texte, reteta, platforma, LUCRU / f"{stamp}_{sufix}.mp4", prefix=platforma)
    reteta = {**reteta, "texte": cu_text}

    log(f"\n===== {ETICHETE[platforma]} =====")
    log("Rețetă: " + ", ".join(f"{k}={v}" for k, v in reteta.items() if k != "texte"))
    log("Mișcări: " + ", ".join(miscari))
    log("Tranziții: " + ", ".join(t or "tăietură" for t, _ in tranzitii))
    log("Texte pe cadre: " + " | ".join(f"{i + 1}: {t or '-'}" for i, t in enumerate(texte)))
    log(f"----- DESCRIERE -----\n{descriere}\n---------------------")
    log(f"Clip creat: {video.name} ({total:.1f} s)")
    return video, descriere, reteta


def pregateste_candidati(candidati_drive, drive):
    rez = []
    for i, f in enumerate(candidati_drive):
        src = drive.descarca(f["id"], LUCRU / f"orig_{i}_{f['name']}".replace("/", "_"))
        if Path(f["name"]).suffix.lower() in EXT_VIDEO:
            durata, hdr = info_video(src)
            if durata < 1.0:
                log(f"! Clipul {f['name']} e prea scurt, îl sar.")
                continue
            oriz = video_orizontal(src)
            c = captura_video(src, LUCRU / f"cadru_{i}.jpg", durata, hdr, oriz)
            rez.append({"f": f, "tip": "video", "sursa": src, "cadru": c, "durata": durata, "hdr": hdr,
                        "orizontal": oriz})
        else:
            c = pregateste_poza(src, LUCRU / f"cadru_{i}.jpg")
            rez.append({"f": f, "tip": "poza", "cadru": c})
        rez[-1]["mic"] = miniatura(c, LUCRU / f"mic_{i}.jpg")
    return rez


def main():
    mod = p.SETARI.get("mod_reel", "auto")
    drive = p.Drive()
    principal = os.environ["DRIVE_FOLDER_ID"].strip()
    id_reels = drive.subfolder(principal, FOLDER_REELS)
    id_postate = drive.subfolder(principal, p.FOLDER_POSTATE)

    fisiere = drive.listeaza(id_reels)
    media = [f for f in fisiere if Path(f["name"]).suffix.lower() in p.EXTENSII | EXT_VIDEO]
    if len(media) < MIN_CADRE:
        log(f"Sunt mai puțin de {MIN_CADRE} poze sau clipuri în „{FOLDER_REELS}”. Nu fac clipul acum.")
        return
    LUCRU.mkdir(exist_ok=True)
    candidati = pregateste_candidati(random.sample(media, min(len(media), MAX_CANDIDATI)), drive)
    if len(candidati) < MIN_CADRE:
        log("Nu sunt destule cadre utilizabile. Nu fac clipul acum.")
        return

    reteta_ig = alege_reteta("instagram")
    cadre = alege_cadrele_ai(candidati, reteta_ig)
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
        reteta_tt["ordine"] = reteta_ig["ordine"]   # aceleași cadre, aceeași ordine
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
    main()
