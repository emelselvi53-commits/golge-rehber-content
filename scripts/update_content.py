#!/usr/bin/env python3
"""
Gölge Rehber: yeni İngilizce kelime ÖNERİLERİ bulur ve suggestions.json dosyasına yazar.

1. Datamuse (ücretsiz) ile her kategori için ilişkili İngilizce kelime adayları bulunur.
2. MyMemory (ücretsiz) ile adaylar Türkçeye çevrilir.
3. Yeni öneriler suggestions.json'a eklenir.

content.json'a DOKUNMAZ. Önerileri uygulamadaki admin paneli gösterir,
kelimeyi kabul etmek, reddetmek ya da düzenlemek orada yapılır.
Bir öneri dosyadan hiç silinmez: böylece reddedilen kelime bir daha önerilmez.

Kullanım:
    python scripts/update_content.py            # suggestions.json'ı günceller
    python scripts/update_content.py --dry-run  # sadece ne ekleyeceğini yazar
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

CONTENT_FILE = "content.json"
SUGGESTIONS_FILE = "suggestions.json"
USER_AGENT = "GolgeRehber-content-bot/1.0 (university student project)"

NEW_WORDS_PER_CATEGORY = 8      # bir çalıştırmada kategori başına en fazla yeni öneri
MAX_SUGGESTIONS_PER_CATEGORY = 150  # dosyadaki toplam öneri sayısı bu sayıya ulaşınca o kategori durur
MAX_TRANSLATE_TRIES = 20        # kategori başına en fazla çeviri denemesi
MIN_FREQUENCY = 1.0             # Datamuse sıklığı (milyon kelimede kaç kez); çok nadir kelimeleri eler
SLEEP_SECONDS = 1.0             # servislere nazik davranmak için istekler arası bekleme

# Her kategori için Datamuse'a sorulacak başlangıç kelimeleri.
SEEDS = {
    "CAFE": ["cafe", "coffee", "tea", "breakfast", "restaurant", "dessert"],
    "MUSEUM": ["museum", "exhibition", "gallery", "painting", "sculpture", "art"],
    "HISTORIC": ["castle", "mosque", "history", "ancient", "monument", "architecture"],
    "PARK": ["park", "garden", "forest", "lake", "playground", "nature"],
    "TRANSPORT": ["bus", "train", "airport", "taxi", "road", "traffic"],
    "SHOP": ["shop", "market", "clothes", "shopping", "store", "price"],
    "CAMPUS": ["university", "student", "library", "exam", "lecture", "school"],
}


class QuotaError(Exception):
    """Servis günlük sınırına ulaştı: kalan işlemi bırakıp ilerlemeyi kaydet."""


def http_get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


# ---------- Datamuse: aday kelimeler ----------

def datamuse_candidates(seed):
    query = urllib.parse.urlencode({"rel_trg": seed, "max": 40, "md": "pf"})
    time.sleep(SLEEP_SECONDS)
    try:
        return http_get_json("https://api.datamuse.com/words?" + query)
    except Exception as error:  # noqa: BLE001 - tek bir hata tüm işi durdurmasın
        print(f"  ! Datamuse '{seed}' için cevap vermedi: {error}")
        return []


def is_good_candidate(entry):
    word = entry.get("word", "")
    if not re.fullmatch(r"[a-z]{3,14}", word):   # tek, küçük harfli, kısa kelime
        return False
    tags = entry.get("tags", [])
    if word.endswith("s") and not word.endswith("ss"):   # çoğul kelimeleri atla
        return False
    if "n" not in tags:                          # sadece isim (ders için en kullanışlısı)
        return False
    frequency = 0.0
    for tag in tags:
        if tag.startswith("f:"):
            frequency = float(tag[2:])
    return frequency >= MIN_FREQUENCY


def find_candidates(category, known_words):
    """Kategorinin aday kelimeleri: birden fazla başlangıç kelimesinde çıkanlar öne alınır."""
    appearances = defaultdict(int)
    best_score = defaultdict(int)
    for seed in SEEDS[category]:
        for entry in datamuse_candidates(seed):
            if not is_good_candidate(entry):
                continue
            word = entry["word"]
            if word in known_words:
                continue
            appearances[word] += 1
            best_score[word] = max(best_score[word], entry.get("score", 0))
    ranked = sorted(appearances, key=lambda w: (-appearances[w], -best_score[w]))
    return ranked


# ---------- MyMemory: Türkçe çeviri ----------

def turkish_lower(text):
    return text.replace("İ", "i").replace("I", "ı").lower()


def normalize_translation(text):
    text = text.strip()
    if text.isupper():
        return turkish_lower(text)
    if text and text[0].isupper() and not text[1:2].isupper():
        return turkish_lower(text[0]) + text[1:]
    return text


def translate(word):
    """Kelimeyi Türkçeye çevirir. Güvenilir sonuç yoksa None döner."""
    params = {"q": word, "langpair": "en|tr"}
    email = os.environ.get("MYMEMORY_EMAIL")
    if email:
        params["de"] = email   # e-posta verilince günlük sınır 50.000 karaktere çıkar
    time.sleep(SLEEP_SECONDS)
    try:
        data = http_get_json("https://api.mymemory.translated.net/get?" + urllib.parse.urlencode(params))
    except Exception as error:  # noqa: BLE001
        print(f"  ! MyMemory '{word}' için cevap vermedi: {error}")
        return None

    status = str(data.get("responseStatus"))
    main_text = (data.get("responseData") or {}).get("translatedText") or ""
    if "MYMEMORY WARNING" in main_text.upper() or data.get("quotaFinished") or status == "429":
        raise QuotaError("MyMemory günlük sınırı doldu")
    if status != "200":
        return None

    options = []
    for match in data.get("matches", []):
        if str(match.get("segment", "")).strip().lower() != word:
            continue
        translation = str(match.get("translation", "")).strip()
        if translation:
            options.append((float(match.get("quality") or 0), float(match.get("match") or 0), translation))
    if options:
        options.sort(reverse=True)   # önce kalite, sonra eşleşme oranı
        translation = options[0][2]
    else:
        translation = main_text

    translation = normalize_translation(translation).strip(" .;:,!?")
    if not re.search(r"[a-zçğıöşüA-ZÇĞİÖŞÜ]", translation):
        return None
    if len(translation.split()) > 3 or re.search(r"\d", translation):
        return None
    if turkish_lower(translation) == word:   # çevrilmemiş, olduğu gibi kalmış
        return None
    return translation


# ---------- dosya okuma/yazma ----------

def load_known_words():
    """content.json'daki kelimeler: bunlar zaten listede, tekrar önerilmez."""
    if not os.path.exists(CONTENT_FILE):
        return set()
    with open(CONTENT_FILE, encoding="utf-8") as file:
        data = json.load(file)
    return {item["english"].lower() for item in data["items"] if item["type"] == "WORD"}


def load_suggestions():
    if not os.path.exists(SUGGESTIONS_FILE):
        return []
    with open(SUGGESTIONS_FILE, encoding="utf-8") as file:
        return json.load(file)["items"]


def save_suggestions(items):
    lines = ["    " + json.dumps(item, ensure_ascii=False) for item in items]
    text = '{"items": [\n%s\n]}\n' % ",\n".join(lines)
    json.loads(text)   # yazmadan önce son kontrol: geçerli JSON mu?
    with open(SUGGESTIONS_FILE, "w", encoding="utf-8") as file:
        file.write(text)


def main():
    dry_run = "--dry-run" in sys.argv
    suggestions = load_suggestions()
    known_words = load_known_words() | {item["english"].lower() for item in suggestions}
    added = []

    try:
        for category in SEEDS:
            current = sum(1 for i in suggestions if i["category"] == category)
            room = min(NEW_WORDS_PER_CATEGORY, MAX_SUGGESTIONS_PER_CATEGORY - current)
            if room <= 0:
                print(f"{category}: öneri dosyası dolu ({current} öneri), atlandı")
                continue
            print(f"{category}: aday aranıyor...")
            tries, found = 0, 0
            for word in find_candidates(category, known_words):
                if found >= room or tries >= MAX_TRANSLATE_TRIES:
                    break
                tries += 1
                turkish = translate(word)
                if turkish is None:
                    print(f"  - {word}: güvenilir çeviri yok, atlandı")
                    continue
                print(f"  + {word} = {turkish}")
                new_item = {"category": category, "english": word, "turkish": turkish}
                suggestions.append(new_item)
                known_words.add(word)
                added.append(new_item)
                found += 1
    except QuotaError as error:
        print(f"! {error}; şimdiye kadar bulunanlar kaydedilecek")

    print(f"\nToplam {len(added)} yeni öneri.")
    if not added:
        print("Değişiklik yok, dosya yazılmadı.")
        return
    if dry_run:
        print("--dry-run: dosya yazılmadı.")
        return
    save_suggestions(suggestions)
    print(f"{SUGGESTIONS_FILE} yazıldı, toplam {len(suggestions)} öneri.")


if __name__ == "__main__":
    main()
