"""
Reel automat din poze puse în folderul „Reels” din Google Drive.

Variante:
  - Instagram (implicit): cadre de 2,5 s, tăieturi sec, 3 texte, descriere de vânzare.
  - TikTok (opțional, "stil_tiktok": true în setari.json): cadre de 1,8 s, hook în primele secunde,
    texte mai scurte, descriere de 1-2 propoziții și 3-5 hashtag-uri.

Mod (setari.json, "mod_reel"):
  - "telegram": trimite clipurile, descrierile și hashtag-urile pe Telegram
  - "manual":   salvează clipul și descrierea în folderul gata_de_postat din repository
  - "auto":     publică pe Instagram
"""

import base64
import datetime
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

import publica as p

ROOT = Path(__file__).resolve().parent
LUCRU = ROOT / "_lucru_reel"
MUZICA = ROOT / "muzica"
GATA = ROOT / "gata_de_postat"
FOLDER_REELS = "Reels"
MIN_POZE, MAX_POZE, MAX_CANDIDATI = 3, 6, 8
FPS = 30
W, H = 1080, 1920
FACTOR_ZOOM = 3
ZOOM_PAS, ZOOM_MAX = 0.0005, 1.08
CULOARE_TEXT = (255, 255, 255, 255)   # alb, cu umbră discretă pentru lizibilitate
FONTURI = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]
MODEL_REZERVA = "claude-haiku-5-5"

# parametrii pe variantă
STILURI = {
    "instagram": {
        "eticheta": "INSTAGRAM Reel",
        "secunde_cadru": 2.5,
        "secunde_text": 3.3,
        "texte": 3,
        "hashtaguri_total": 10,
        "sufix": "reel",
    },
    "tiktok": {
        "eticheta": "TIKTOK",
        "secunde_cadru": 1.8,
        "secunde_text": 2.5,
        "texte": 3,
        "hashtaguri_total": 5,
        "sufix": "tiktok",
    },
}

UNGHIURI = [
    "liniște și deconectare de la oraș",
    "un weekend romantic în doi",
    "vacanță cu familia și copiii",
    "escapadă cu prietenii",
    "weekend de iarnă, cu căldură și șemineu",
    "relaxare totală, cu saună, terasă și natură",
    "sejur de lucru sau de recuperare, departe de agitație",
    "aventură și explorare în zonă",
]


def log(mesaj):
    print(mesaj, flush=True)


def stil_tiktok_activ():
    return bool(p.SETARI.get("stil_tiktok", False))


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
                timeout=120,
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


def alege_pozele_ai(candidati, mici):
    """AI-ul alege și ordonează 4-6 poze. Dacă nu reușește, alege la întâmplare."""
    text = (
        f"Ai {len(candidati)} poze pentru un Reel de Instagram al unei cabane A-frame. "
        "Alege 4 până la 6 poze: bine luminate, fără blur, cu cadre atractive, fără poze aproape identice. "
        "Ordonează-le: întâi un exterior sau o priveliște, apoi interior, apoi detalii (dormitor, baie, "
        "bucătărie, terasă), iar ultima să fie o imagine frumoasă de exterior sau de atmosferă. "
        'Răspunde DOAR cu JSON, fără alt text: {"ordine": [numerele pozelor în ordinea aleasă, începând cu 1]}'
    )
    continut = []
    for i, m in enumerate(mici, 1):
        continut.append({"type": "text", "text": f"Poza {i}:"})
        continut.append(imagine_b64(m))
    continut.append({"type": "text", "text": text})

    date = json_din_text(ai(continut))
    try:
        ordine, vazute = [], set()
        for n in date["ordine"]:
            n = int(n) - 1
            if 0 <= n < len(candidati) and n not in vazute:
                vazute.add(n)
                ordine.append(candidati[n])
        if len(ordine) >= MIN_POZE:
            return ordine[:MAX_POZE]
    except (TypeError, ValueError, KeyError):
        pass
    log("! AI-ul nu a ales poze, aleg la întâmplare.")
    return candidati[:MAX_POZE]


def texte_pe_poze(mici, note_text: str, stil: str):
    """Câte un text pentru fiecare poză, care descrie ce se vede în ea (pat, living, terasă etc.).
    Întoarce o listă de aceeași lungime cu pozele; „” înseamnă fără text pe cardul respectiv."""
    n = len(mici)
    if stil == "tiktok":
        cerinta = (
            "Pentru FIECARE poză, scrie un text scurt (2 până la 5 cuvinte) care descrie ce se vede în ea. "
            "Prima poză primește un HOOK: o întrebare sau o provocare. "
        )
    else:
        cerinta = (
            "Pentru FIECARE poză, scrie un text scurt (3 până la 6 cuvinte, în română cu diacritice) "
            "care descrie ce se vede în ea, de exemplu patul, livingul, terasa sau priveliștea. "
        )
    cerinta += (
        "Textul trebuie să corespundă exact cu ce arată poza, nu cu alte detalii. "
        "Fără ghilimele, fără emoji, fără punct final."
    )
    content = []
    for i, m in enumerate(mici, 1):
        content.append({"type": "text", "text": f"Poza {i}:"})
        content.append(imagine_b64(m))
    content.append({"type": "text", "text": (
        cerinta + "\nNote (dacă există): " + (note_text or "(niciuna)") + "\n"
        + f'Răspunde DOAR cu JSON: {{"texte": [{n} texte, în ordinea pozelor]}}'
    )})
    date = json_din_text(ai(content))
    try:
        lista = [str(t).strip().strip('"„”“').strip() for t in date["texte"]]
    except (TypeError, KeyError):
        log("! AI-ul nu a returnat texte pe poze. Clipul rămâne fără text.")
        return [""] * n
    lista = (lista + [""] * n)[:n]
    return [t if t and "\n" not in t and len(t.split()) <= 7 else "" for t in lista]


def descrieri_anterioare(n=5):
    """Ultimele n descrieri din istoric.csv, ca AI-ul să nu repete formulările."""
    import csv
    fisier = ROOT / "istoric.csv"
    if not fisier.exists():
        return []
    with fisier.open(encoding="utf-8", newline="") as f:
        randuri = list(csv.DictReader(f))
    return [(r.get("descriere") or "")[:300] for r in randuri[-n:] if r.get("descriere")]


def descriere_reel(note_text: str, texte: list, stil: str):
    """Descriere de vânzare, diferită pentru fiecare clip, bazată pe detaliile cabanei
    și pe textele de pe ecran. Nu primește imaginea. Pentru TikTok e mai scurtă."""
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
        f"Notă de la proprietar (dacă există): {note_text or '(niciuna)'}\n\n"
    )
    limita = max(1, STILURI[stil]["hashtaguri_total"] - len(p.SETARI.get("hashtaguri_fixe", [])))
    hashtaguri_cerinta = (
        f"HASHTAG-URI: {limita} în total, fără #, fără spații, fără duplicate. "
        "Amestecă câteva locale (Iași, Moldova, România) cu câteva de nișă (cabană A-frame, escapadă, weekend în natură). "
        "Nu pune hashtag-uri nerelevante.\n"
    )
    if stil == "tiktok":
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

    # 1. JSON
    date = json_din_text(ai([{"type": "text", "text": context + evitare + reguli + hashtaguri_cerinta +
        f'Răspunde DOAR cu JSON: {{"text": "descrierea", "hashtaguri": ["{limita} hashtag-uri, fără #"]}}'}]))
    if date and date.get("text"):
        return p.construieste_descriere(date["text"], list(date.get("hashtaguri", []))[:limita])

    # 2. text simplu
    log("! Răspunsul în JSON nu s-a putut citi, cer textul simplu.")
    simplu = ai([{"type": "text", "text": context + evitare + reguli +
        "Răspunde doar cu textul descrierii, fără JSON și fără hashtag-uri."}])
    if simplu:
        return p.construieste_descriere(simplu.strip().strip('"„”“'), [])

    # 3. ultima variantă
    log("! AI-ul nu a răspuns. Folosesc descrierea implicită.")
    return p.descriere_implicita()


# ---------------------------------------------------------------- imagini
def alege_muzica():
    if not MUZICA.exists():
        return None
    piese = [f for f in MUZICA.iterdir() if f.suffix.lower() in {".mp3", ".m4a", ".wav"}]
    return random.choice(piese) if piese else None


def cadru(sursa: Path, dest: Path) -> Path:
    img = ImageOps.exif_transpose(Image.open(sursa)).convert("RGB")
    img = ImageOps.fit(img, (W, H), Image.LANCZOS)
    img = ImageOps.autocontrast(img, cutoff=1)
    img = ImageEnhance.Brightness(img).enhance(1.03)
    img = ImageEnhance.Contrast(img).enhance(1.05)
    img = ImageEnhance.Color(img).enhance(1.10)
    r, g, b = img.split()
    r = r.point(lambda v: min(255, int(v * 1.04)))
    b = b.point(lambda v: int(v * 0.96))
    img = Image.merge("RGB", (r, g, b))
    img.save(dest, "JPEG", quality=92)
    return dest


def font(marime):
    for f in FONTURI:
        if Path(f).exists():
            return ImageFont.truetype(f, marime)
    return ImageFont.load_default(size=marime)


def marime_comuna(texte):
    marime = 72
    while marime > 30:
        f = font(marime)
        if all(
            (lambda bb: bb[2] - bb[0])(ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), t, font=f))
            <= W * 0.74
            for t in texte
        ):
            break
        marime -= 2
    return marime


def deseneaza_text(text: str, marime: int, dest: Path) -> Path:
    f = font(marime)
    l, t, r_, b_ = ImageDraw.Draw(Image.new("RGB", (1, 1))).textbbox((0, 0), text, font=f)
    strat = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(strat)
    x = (W - (r_ - l)) / 2
    y = H * 0.50 - (b_ - t) / 2 - t
    d.text((x + 3, y + 3), text, font=f, fill=(0, 0, 0, 170))
    d.text((x, y), text, font=f, fill=CULOARE_TEXT)
    strat.save(dest, "PNG")
    return dest


# ---------------------------------------------------------------- video
def construieste_video(cadre, muzica, texte, secunde_cadru, secunde_text, iesire: Path) -> Path:
    n = len(cadre)
    durata = round(n * secunde_cadru, 2)
    cadri = int(secunde_cadru * FPS)

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for c in cadre:
        cmd += ["-framerate", str(FPS), "-loop", "1", "-t", str(secunde_cadru), "-i", str(c)]
    for t in texte:
        cmd += ["-framerate", str(FPS), "-loop", "1", "-t", str(durata), "-i", str(t)]

    filtre = []
    for i in range(n):
        filtre.append(
            f"[{i}:v]trim=end_frame=1,setpts=PTS-STARTPTS,"
            f"scale={W * FACTOR_ZOOM}:{H * FACTOR_ZOOM},setsar=1,"
            f"zoompan=z='min(zoom+{ZOOM_PAS},{ZOOM_MAX})':d={cadri}"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":s={W}x{H}:fps={FPS},format=yuv420p[v{i}]"
        )
    filtre.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[base]")

    ultimul = "base"
    K = len(texte)
    L = durata / K  # fiecare text are „cardul” lui, cu o pauză scurtă între ele
    for k in range(K):
        start = round(k * L + 0.15, 2)
        end = round((k + 1) * L - 0.15, 2)
        filtre.append(
            f"[{n + k}:v]format=rgba,"
            f"fade=t=in:st={start}:d=0.25:alpha=1,"
            f"fade=t=out:st={end - 0.25:.2f}:d=0.25:alpha=1[t{k}]"
        )
        filtre.append(f"[{ultimul}][t{k}]overlay=0:0[o{k}]")
        ultimul = f"o{k}"

    harti = ["-map", f"[{ultimul}]"]
    audio = []
    if muzica:
        idx = n + K
        cmd += ["-stream_loop", "-1", "-i", str(muzica)]
        filtre.append(f"[{idx}:a]atrim=0:{durata},afade=t=out:st={durata - 1.5:.2f}:d=1.5[a]")
        harti += ["-map", "[a]"]
        audio = ["-c:a", "aac", "-b:a", "128k"]

    cmd += ["-filter_complex", ";".join(filtre), *harti,
            "-c:v", "libx264", "-preset", "medium", "-crf", "23",
            "-pix_fmt", "yuv420p", "-r", str(FPS), "-t", str(durata),
            "-movflags", "+faststart", *audio, str(iesire)]
    subprocess.run(cmd, check=True)
    return iesire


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


def trimite_pe_telegram(video: Path, descriere: str, eticheta: str):
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    text, hashtaguri = split_descriere(descriere)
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
def produ_varianta(stil, cadre, mici, note, stamp):
    """Creează un clip și descrierea lui pentru un stil (instagram sau tiktok).
    Fiecare poză are textul ei, care apare doar pe cardul acelei poze."""
    par = STILURI[stil]
    texte = texte_pe_poze(mici, " ".join(note), stil)
    cu_text = [t for t in texte if t]
    descriere = descriere_reel(" ".join(note), cu_text, stil)
    marime = marime_comuna(cu_text) if cu_text else 60
    imagini_text = []
    for k, t in enumerate(texte):
        imagini_text.append(deseneaza_text(t, marime, LUCRU / f"{stil}_text_{k}.png"))
    video = construieste_video(cadre, alege_muzica(), imagini_text,
                               par["secunde_cadru"], par["secunde_text"],
                               LUCRU / f"{stamp}_{par['sufix']}.mp4")
    log(f"\n----- {par['eticheta']} -----\n{descriere}\n")
    log("Texte pe poze: " + " | ".join(f"{i + 1}: {t or '-'}" for i, t in enumerate(texte)))
    log(f"Clip creat: {video.name}")
    return video, descriere


def main():
    mod = p.SETARI.get("mod_reel", "auto")
    drive = p.Drive()
    principal = os.environ["DRIVE_FOLDER_ID"].strip()
    id_reels = drive.subfolder(principal, FOLDER_REELS)
    id_postate = drive.subfolder(principal, p.FOLDER_POSTATE)

    fisiere = drive.listeaza(id_reels)
    poze = [f for f in fisiere if Path(f["name"]).suffix.lower() in p.EXTENSII]
    if len(poze) < MIN_POZE:
        log(f"Sunt mai puțin de {MIN_POZE} poze în „{FOLDER_REELS}”. Nu fac clipul acum.")
        return
    candidati_drive = random.sample(poze, min(len(poze), MAX_CANDIDATI))

    LUCRU.mkdir(exist_ok=True)
    cadre_cand, mici = [], []
    for i, f in enumerate(candidati_drive):
        src = drive.descarca(f["id"], LUCRU / f"orig_{i}_{f['name']}".replace("/", "_"))
        c = cadru(src, LUCRU / f"cadru_{i}.jpg")
        cadre_cand.append((f, c))
        m = LUCRU / f"mic_{i}.jpg"
        im = Image.open(c)
        im.thumbnail((512, 512))
        im.save(m, "JPEG", quality=80)
        mici.append(m)

    alese_perechi = alege_pozele_ai(cadre_cand, mici)
    alese = [f for f, _ in alese_perechi]
    cadre = [c for _, c in alese_perechi]
    log("Poze alese: " + ", ".join(f["name"] for f in alese))
    note = [x for x in (p.nota_pentru(f, fisiere, drive) for f in alese) if x]
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")

    mici_alese = []
    for i, c in enumerate(cadre):
        m = LUCRU / f"ales_{i}.jpg"
        im = Image.open(c)
        im.thumbnail((512, 512))
        im.save(m, "JPEG", quality=80)
        mici_alese.append(m)

    variante = []
    video, descriere = produ_varianta("instagram", cadre, mici_alese, note, stamp)
    variante.append(("instagram", video, descriere))
    if stil_tiktok_activ():
        video_tt, descriere_tt = produ_varianta("tiktok", cadre, mici_alese, note, stamp)
        variante.append(("tiktok", video_tt, descriere_tt))

    if p.DOAR_TEST:
        log("Mod TEST: nu s-a salvat și nu s-a trimis nimic.")
        return

    if mod == "telegram":
        for stil, v, d in variante:
            trimite_pe_telegram(v, d, STILURI[stil]["eticheta"])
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
