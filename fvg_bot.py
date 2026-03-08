"""
=============================================================
  BİNANCE FVG (Fair Value Gap) KRİPTO BOTU
  Strateji: 1 dakikalık FVG bölgesine girince AL,
            bir sonraki FVG bölgesine gelince SAT
  Timeframe: 1 Dakika
=============================================================
"""

import time
import logging
from binance.client import Client
from binance.exceptions import BinanceAPIException

# ─────────────────────────────────────────
#  ⚙️  AYARLAR — Sadece burayı düzenle
# ─────────────────────────────────────────

API_KEY    = "BURAYA_BINANCE_API_KEY_YAZ"
API_SECRET = "BURAYA_BINANCE_API_SECRET_YAZ"

SYMBOL     = "PIUSDT"     # Pi Network / USDT
INTERVAL   = "1m"         # 1 dakikalık mum
MIKTAR     = 0.001        # Her işlemde kullanılacak coin miktarı
BEKLEME    = 30           # Kaç saniyede bir kontrol etsin (30 saniye)

# Zarar durdur yüzdesi (0.02 = %2, 0 = kapalı)
ZARAR_DURDUR_YUZDE = 0.02

# FVG geçerlilik için minimum boşluk yüzdesi (0.001 = %0.1)
MIN_FVG_YUZDE = 0.001

# ─────────────────────────────────────────
#  LOG AYARLARI
# ─────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("fvg_bot.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger()

# ─────────────────────────────────────────
#  FVG HESAPLAMA
# ─────────────────────────────────────────

def fvg_bul(mumlar: list) -> list:
    """
    3'lü mum grubunda FVG (Fair Value Gap) arar.
    
    Bullish FVG: mum[0].high < mum[2].low  → arada boşluk var, fiyat yukarı
    Bearish FVG: mum[0].low  > mum[2].high → arada boşluk var, fiyat aşağı
    
    Her FVG şu bilgileri içerir:
      - tur      : "bullish" veya "bearish"
      - ust       : FVG bölgesinin üst sınırı
      - alt       : FVG bölgesinin alt sınırı
      - orta      : Bölgenin ortası (giriş hedefi)
      - indeks    : Hangi mumda oluştu
    """
    fvg_listesi = []

    for i in range(2, len(mumlar)):
        m0 = mumlar[i - 2]   # Sol mum
        m2 = mumlar[i]       # Sağ mum (şimdiki)

        # Bullish FVG: sol mumun yükseği < sağ mumun düşüğü
        if m0["high"] < m2["low"]:
            bosluk = m2["low"] - m0["high"]
            yuzde  = bosluk / m0["high"]
            if yuzde >= MIN_FVG_YUZDE:
                fvg_listesi.append({
                    "tur"   : "bullish",
                    "alt"   : m0["high"],
                    "ust"   : m2["low"],
                    "orta"  : (m0["high"] + m2["low"]) / 2,
                    "indeks": i
                })

        # Bearish FVG: sol mumun düşüğü > sağ mumun yükseği
        elif m0["low"] > m2["high"]:
            bosluk = m0["low"] - m2["high"]
            yuzde  = bosluk / m0["low"]
            if yuzde >= MIN_FVG_YUZDE:
                fvg_listesi.append({
                    "tur"   : "bearish",
                    "alt"   : m2["high"],
                    "ust"   : m0["low"],
                    "orta"  : (m2["high"] + m0["low"]) / 2,
                    "indeks": i
                })

    return fvg_listesi


def fiyat_fvgde_mi(fiyat: float, fvg: dict) -> bool:
    """Güncel fiyat verilen FVG bölgesinin içinde mi?"""
    return fvg["alt"] <= fiyat <= fvg["ust"]


# ─────────────────────────────────────────
#  MUM VERİSİ ÇEKME
# ─────────────────────────────────────────

def mumlari_getir(client: Client, symbol: str, interval: str, limit: int = 100) -> list:
    """Binance'den son N mumu çeker ve düzenli formata çevirir."""
    ham = client.get_klines(symbol=symbol, interval=interval, limit=limit)
    mumlar = []
    for m in ham:
        mumlar.append({
            "zaman" : m[0],
            "open"  : float(m[1]),
            "high"  : float(m[2]),
            "low"   : float(m[3]),
            "close" : float(m[4]),
        })
    return mumlar


# ─────────────────────────────────────────
#  EMİR VERME
# ─────────────────────────────────────────

def al_emri_ver(client: Client, symbol: str, miktar: float):
    """Piyasa fiyatından AL emri gönderir."""
    try:
        emir = client.order_market_buy(symbol=symbol, quantity=miktar)
        log.info(f"✅ AL EMRİ VERİLDİ | {symbol} | Miktar: {miktar} | ID: {emir['orderId']}")
        return emir
    except BinanceAPIException as e:
        log.error(f"❌ AL emri hatası: {e}")
        return None


def sat_emri_ver(client: Client, symbol: str, miktar: float):
    """Piyasa fiyatından SAT emri gönderir."""
    try:
        emir = client.order_market_sell(symbol=symbol, quantity=miktar)
        log.info(f"✅ SAT EMRİ VERİLDİ | {symbol} | Miktar: {miktar} | ID: {emir['orderId']}")
        return emir
    except BinanceAPIException as e:
        log.error(f"❌ SAT emri hatası: {e}")
        return None


# ─────────────────────────────────────────
#  ANA BOT DÖNGÜSÜ
# ─────────────────────────────────────────

def botu_calistir():
    log.info("🤖 FVG Botu başlatılıyor...")
    log.info(f"   Sembol     : {SYMBOL}")
    log.info(f"   Timeframe  : {INTERVAL}")
    log.info(f"   Miktar     : {MIKTAR}")
    log.info(f"   Zarar Dur  : %{ZARAR_DURDUR_YUZDE * 100}")
    log.info("─" * 55)

    client = Client(API_KEY, API_SECRET)

    pozisyon_var     = False    # Şu an pozisyonda mıyız?
    alis_fiyati      = 0.0      # Kaçtan girdik?
    giris_fvg        = None     # Hangi FVG'den girdik?
    pozisyon_turu    = None     # "long" veya "short"

    while True:
        try:
            # 1) Mum verilerini çek
            mumlar       = mumlari_getir(client, SYMBOL, INTERVAL, limit=100)
            guncel_fiyat = mumlar[-1]["close"]

            # 2) Tüm FVG'leri bul
            fvg_listesi  = fvg_bul(mumlar)

            log.info(f"📊 {SYMBOL} | Fiyat: {guncel_fiyat:.4f} | Bulunan FVG: {len(fvg_listesi)}")

            # FVG'leri logla
            for fvg in fvg_listesi[-3:]:  # Son 3 FVG'yi göster
                sembol = "🟢" if fvg["tur"] == "bullish" else "🔴"
                log.info(f"   {sembol} {fvg['tur'].upper()} FVG | Alt: {fvg['alt']:.4f} | Üst: {fvg['ust']:.4f}")

            # ── POZİSYON YOKSA: Giriş sinyali ara ──
            if not pozisyon_var:

                for fvg in reversed(fvg_listesi):  # En güncel FVG'den başla
                    if fiyat_fvgde_mi(guncel_fiyat, fvg):

                        if fvg["tur"] == "bullish":
                            log.info(f"📈 BULLISH FVG'ye GİRİLDİ! | Bölge: {fvg['alt']:.4f} - {fvg['ust']:.4f}")
                            emir = al_emri_ver(client, SYMBOL, MIKTAR)
                            if emir:
                                pozisyon_var   = True
                                alis_fiyati    = guncel_fiyat
                                giris_fvg      = fvg
                                pozisyon_turu  = "long"
                            break

                        elif fvg["tur"] == "bearish":
                            log.info(f"📉 BEARISH FVG'ye GİRİLDİ! | Bölge: {fvg['alt']:.4f} - {fvg['ust']:.4f}")
                            # Not: Short için futures hesabı gerekir
                            # Spot hesapta sadece long işlem yapılır
                            log.info("⚠️  Bearish FVG tespit edildi (Short için Futures gerekli)")
                            break

            # ── POZİSYON VARSA: Çıkış sinyali ara ──
            else:
                cikis_yapildi = False

                # Zarar durdur kontrolü
                if ZARAR_DURDUR_YUZDE > 0:
                    zarar_esigi = alis_fiyati * (1 - ZARAR_DURDUR_YUZDE)
                    if guncel_fiyat <= zarar_esigi:
                        log.warning(f"🛑 ZARAR DURDUR! Giriş: {alis_fiyati:.4f} | Güncel: {guncel_fiyat:.4f}")
                        sat_emri_ver(client, SYMBOL, MIKTAR)
                        zarar = (guncel_fiyat - alis_fiyati) * MIKTAR
                        log.info(f"📉 Zarar: {zarar:.4f} USDT")
                        pozisyon_var  = False
                        alis_fiyati   = 0.0
                        giris_fvg     = None
                        pozisyon_turu = None
                        cikis_yapildi = True

                # Bir sonraki FVG'ye ulaşıldı mı?
                if not cikis_yapildi:
                    for fvg in reversed(fvg_listesi):
                        # Giriş yaptığımız FVG'yi atla
                        if giris_fvg and fvg["indeks"] == giris_fvg["indeks"]:
                            continue

                        if fiyat_fvgde_mi(guncel_fiyat, fvg):
                            log.info(f"🎯 YENİ FVG'ye ULAŞILDI! | {fvg['tur'].upper()} | Bölge: {fvg['alt']:.4f} - {fvg['ust']:.4f}")
                            emir = sat_emri_ver(client, SYMBOL, MIKTAR)
                            if emir:
                                kar_zarar = (guncel_fiyat - alis_fiyati) * MIKTAR
                                log.info(f"💰 İşlem Sonucu: {'+' if kar_zarar >= 0 else ''}{kar_zarar:.4f} USDT")
                                pozisyon_var  = False
                                alis_fiyati   = 0.0
                                giris_fvg     = None
                                pozisyon_turu = None
                            break
                    else:
                        log.info(f"⏳ Pozisyon tutuluyor... | Giriş: {alis_fiyati:.4f} | Güncel: {guncel_fiyat:.4f} | Fark: {((guncel_fiyat - alis_fiyati) / alis_fiyati * 100):.2f}%")

        except BinanceAPIException as e:
            log.error(f"❌ Binance API hatası: {e}")
        except Exception as e:
            log.error(f"❌ Beklenmeyen hata: {e}")

        time.sleep(BEKLEME)


# ─────────────────────────────────────────
#  BAŞLAT
# ─────────────────────────────────────────

if __name__ == "__main__":
    botu_calistir()
