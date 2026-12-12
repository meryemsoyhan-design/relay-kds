# Relay KDS — Kriz Anında Otonom Tedarik ve Alternatif Rota Karar Destek Sistemi

**Relay Karar Destek Sistemi (Relay KDS) · AUTODEFENSE Senaryo 1 (Arka Hat) · v3**

Relay KDS, liman/rota kesintisinde kritik bileşenlerin stok darboğazını önceden tespit eder. Her bileşen için dört alternatif tedarik planı üretir. Planları olası tüm sipariş dağılımlarını tarayarak **kesin** olarak hesaplar. Her kararın yetki seviyesini (Otonom / Yönetici / Kriz Masası) YBS ile kilitlenen kurallara göre belirler. Sistem karar desteği verir; gerçek satın alma emri oluşturmaz.

---

## 1. Kurulum ve çalıştırma

Python 3.10 veya üzeri gerekir.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
python -m pytest -q tests     # 481 doğrulama testi, ~3 sn
```

## 2. Dosyalar

| Dosya | İçerik |
|---|---|
| `decision_engine.py` | Karar motoru: girdi doğrulama, risk modeli, stok modeli, plan üretimi, yetki kuralları, portföy, KPI |
| `app.py` | Yönetici odaklı Streamlit arayüzü |
| `scenario.json` | Organizatörün ham verisi; **hiç değiştirilmedi** (SHA-256 testle korunuyor) |
| `relay_policy.json` | YBS ile kilitlenen ek kurallar ve model kararları |
| `relay_team.json` | Başlıkta görünen ürün ve ekip bilgileri |
| `assets/` | Relay KDS logosu (şeffaf PNG) ve sekme simgesi |
| `ciktilar/relay_kds_zenginlestirilmis.json` | Ham veriden türetilen analitik alanlar |
| `tests/test_engine.py` | Bağımsız kaba-kuvvet ve simülasyon karşılaştırmalı testler |
| `DEGISIKLIKLER.md` | Sürümler arası değişiklikler |

## 3. Kilitlenen kararlar (CP1 kural listesi)

| # | Konu | Karar | Kaynak |
|---|---|---|---|
| 1 | Tedarikçi riski | **1 − güvenilirlik × (1 − rota riski)**. Sevkiyat, tedarikçi zamanında üretir **ve** rota aksamazsa gelir. | Ekip kararı |
| 2 | Riskli sevkiyat başarısız olursa | Hedef ufuk (14 gün) içinde hiç gelmez (temkinli) | Ekip kararı |
| 3 | Stok modeli | Stok eksiye düşmez; stok bitince üretim durur, kayıp telafi edilmez, her gün için `daily_stockout_penalty_usd` işler | Ekip kararı |
| 4 | Otonom için önem/aciliyet | CRITICAL veya HIGH bileşende stok KRİTİK ya da UYARI ise sipariş **en az Yönetici** onayı ister (R9) | Ekip kararı |
| 5 | %15 maliyet sapması | Aynı miktarın en ucuz **aktif** planına göre ölçülür | Ekip kararı |
| 6 | Yüksek risk eşikleri | Tedarikçi riski 0,25'e kadar otonom; 0,25–0,55 Yönetici; 0,55 üstü Kriz Masası | Kitapçık + YBS şablonu |
| 7 | Kritik görev kesintisi | CRITICAL bileşende plan duruş veya eksik miktar bırakıyorsa Kriz Masası | Kitapçık |
| 8 | Onay tutarı | Bileşen planının toplamı; sipariş bölünerek limit altında kalınamaz | Ekip kararı |
| 9 | Bütçe aşımı | Önerilerin toplamı 350.000 $'ı aşarsa portföy kararı Kriz Masası'na gider; bütçeye sığan en iyi dağıtım da sunulur | Ekip kararı |
| 10 | Stres testleri | Değerler organizatör JSON'undaki `stress_test_presets` kaydından okunur (TEST-1A: 13 ve 10) | Organizatör verisi |
| 11 | Kesintideki tedarikçi | SUP-01 ve SUP-05'ten yeni sipariş verilmez; yoldaki sevkiyatları varsayılan olarak ihtiyaçtan düşülmez | Kitapçık + ekip |

## 4. Karar motoru

**Girdi doğrulama:** Hesaplamadan önce tüm mantıksal kısıtlar kontrol edilir. Kontrol edilenler:
- Stok, güvenlik stoğu ve kapasite sıfır veya pozitif tam sayıdır.
- Risk ve güvenilirlik 0–1 aralığındadır.
- Otonom limit ≤ yönetici limiti, otonom risk sınırı ≤ Kriz Masası eşiği ve kritik stok eşiği ≤ uyarı eşiğidir.

Çelişkili bir değer girilirse motor yanlış hesap yapmaz; hangi kuralın bozulduğunu söyleyen açık bir hata verir.

**Stok modeli (kesin, kapalı form):** Toplam hat duruşu = max(0, en derin açık) / d. Açık(τ) = d·τ − S − (τ anından önce gelen sipariş miktarı); varışlardan hemen önceki anlarda ve ufuk sonunda hesaplanır. Sonuç, bağımsız adım adım simülasyonla test edilir.

**Teslimat riski:** Plandaki her sevkiyat kendi tedarikçi riski olasılığıyla gelmeyebilir. 2^k teslimat senaryosunun tamamı hesaplanır. Bunlardan iki sonuç çıkar:
- **Hat duruşu olasılığı**
- **Risk-ayarlı beklenen toplam maliyet** = satın alma + beklenen duruş cezası

**Dört plan:** Bir bileşen için olası tüm tamsayı sipariş dağılımları (ör. CMP-103 için 10.011 dağılım) vektörel olarak taranır ve her plan bu tam listeden seçilir:

| Plan | Seçim kuralı (soldaki ölçüt önce) |
|---|---|
| Dengeli (Önerilen) | beklenen toplam maliyet → en riskli tedarikçi → tedarikçi sayısı → satın alma |
| En ekonomik | satın alma → hat duruşu → beklenen toplam maliyet |
| En hızlı | hat duruşu → son teslim günü → satın alma |
| En düşük risk | en riskli tedarikçinin riski → duruş olasılığı → beklenen duruş → satın alma |

Arama uzayı 2 milyon dağılımı aşarsa (yalnızca aşırı What-If girdilerinde) kafes taraması ve kademeli yerel iyileştirme kullanılır; sonuç ekranda **yaklaşık** diye işaretlenir.

**Portföy (bonus):** Her bileşen için (satın alma, beklenen toplam maliyet) Pareto cephesi çıkarılır. Cepheler birleştirilerek 350.000 $ altında beklenen toplam maliyet kesin olarak en aza indirilir.

## 5. Yetki matrisi (kod ↔ YBS birebir)

En yüksek tetiklenen seviye geçerlidir.

| Kod | Kural | İhlalde |
|---|---|---|
| R1 | Tutar ≤ otonom limit (50.000 $) | Yönetici |
| R2 | Tutar ≤ yönetici limiti (250.000 $) | Kriz Masası |
| R3 | Tutar ≤ toplam acil bütçe (350.000 $) | Kriz Masası |
| R4 | En riskli tedarikçinin birleşik riski ≤ 0,25 | Yönetici |
| R5 | En riskli tedarikçinin birleşik riski ≤ 0,55 | Kriz Masası |
| R6 | Maliyet sapması ≤ %15 | Yönetici |
| R7 | Hedef miktar tam karşılanıyor | CRITICAL → Kriz Masası, diğer → Yönetici |
| R8 | Ufukta hat duruşu yok | CRITICAL → Kriz Masası, diğer → Yönetici |
| R9 | CRITICAL/HIGH bileşende stok KRİTİK/UYARI değil | Yönetici |
| P1 | Önerilerin toplamı ≤ acil bütçe (portföy kuralı) | Kriz Masası |

SLA: Otonom anında · Yönetici 30 dk · Kriz Masası 10 dk (çift onay). Override ve red için gerekçe zorunludur.

**Otonom kararlar insan onayı beklemez.** Seviye 0 çıkan sipariş sistem tarafından kendiliğinden uygulanır ve karar kaydına "OTONOM UYGULANDI" olarak yazılır. Arayüzde onay düğmesi yoktur; yalnızca "Geri al" vardır ve yönetici bunu 30 dk içinde, gerekçe yazarak kullanabilir. Aynı karar iki kez uygulanmaz. Veri değişip öneri değişirse sistem yeniden planlar ve yeni otonom kararı yine kendisi uygular. Seviye 1 ve 2 kararları "ONAY BEKLİYOR" olarak kuyruğa düşer ve ilgili merciin onayını bekler.

Birleşik tedarikçi riskleri: SUP-02 0,164 · SUP-04 0,144 · SUP-03 0,314 · SUP-06 0,420 · SUP-01 0,864 · SUP-05 0,896.

## 6. Başlangıç verisiyle sonuçlar (5 Aralık 2026)

| Bileşen | Önem · Stok | Önerilen plan | Tutar | Duruş olasılığı | Yetki | Tetiklenen kurallar |
|---|---|---|---|---|---|---|
| CMP-101 | CRITICAL · KRİTİK (4 gün) | SUP-02×45 + SUP-03×45 | 182.150 $ | %42,6 | Yönetici | R1, R4, R6, R9 |
| CMP-102 | CRITICAL · UYARI (5,5 gün) | SUP-02×35 + SUP-04×50 | 118.800 $ | %28,5 | Yönetici | R1, R6, R9 |
| CMP-103 | HIGH · UYARI (7 gün) | SUP-04×140 | 43.700 $ | %14,4 | Yönetici | R9 |
| CMP-104 | MEDIUM · NORMAL (12 gün) | SUP-04×16 | 9.760 $ | %14,4 | **Otonom** | — |
| CMP-105 | CRITICAL · KRİTİK (3 gün) | SUP-02×40 + SUP-04×25 + SUP-06×12 | 203.250 $ | %58,5 | Yönetici | R1, R4, R6, R9 |

Hiçbir önerilen planda kesin hat duruşu yok. Önerilerin toplamı 557.660 $ ve 350.000 $ bütçeyi aşıyor, bu yüzden portföy kararı **Kriz Masası**'na gidiyor. Bütçe içindeki en iyi dağıtım 349.750 $ harcıyor; CMP-101 ve CMP-104'ü fonlamadığı için beklenen maliyeti 170.783 $ artırıyor.

## 7. Stres testleri ve jüri sorusu

| Test | Değişiklik (JSON'dan) | Sonuç |
|---|---|---|
| TEST-1A | CMP-101 tüketimi 9→13, CMP-105 tüketimi 7→10 | CMP-101 stok ömrü 4 → 2,77 gün. Öneri hava kargoyu tam kapasite kullanır (SUP-02×45 + SUP-03×70 + SUP-06×31, 274.640 $). Yetki Yönetici → **Kriz Masası**. |
| TEST-1B | SUP-02 CMP-101 kapasitesi 45→20, SUP-03 teslimi 4→7 gün | **3'lü bölünmüş sipariş** (SUP-02×20 + SUP-06×7 + SUP-03×63), duruş yok. Tek tedarikçili hiçbir plan duruşsuz değil. |
| TEST-1C | Otonom limit 50.000→30.000 $ | Hiçbir bileşenin seviyesi değişmez. CMP-103'te R1 kuralı **ek olarak** tetiklenir; bileşen zaten R9 nedeniyle Yönetici onayındaydı. Otonom kalan tek sipariş CMP-104 (9.760 $) yeni limitin altında. |
| Jüri sorusu | Limit −%20 ve birincil tedarikçi +3 gün | Sistem yeni planı, tetiklenen kuralları ve onay merciini anında gösterir. |

**TEST-1C notu:** Kitapçık bu testte "daha önce otonom olan siparişin insan onayına geçmesini" bekliyor. Kural 4 (R9) seçildiği için CMP-103 başlangıçta zaten insan onayında. Ekran bu durumu açıkça gösterir: "Hiçbir bileşenin yetki seviyesi değişmedi; yeni tetiklenen kural: R1". Bu, YBS'nin bilinçli kararıdır ve sunumda böyle savunulmalıdır.

## 8. KPI'lar (canlı)

| KPI | Formül | Hedef | Başlangıç |
|---|---|---|---|
| Kritik Stok Tükenme Oranı | Duruşlu bileşen / toplam × 100 | %0 | %0 (aksiyonsuz %100) |
| Kritik Görev Koruma Oranı | Duruşsuz CRITICAL / toplam CRITICAL × 100 | ≥ %95 | %100 |
| Ortalama Teslimat Riski | Σ duruş olasılığı / siparişli bileşen | bilgi | %31,7 |
| Ortalama Kriz Karar Süresi | Σ SLA / siparişli karar | ≤ 15 dk | 24 dk (eskiden 48 saat) |
| Acil Tedarik Maliyet Sapması | (Acil plan − normal dönem en ucuz) / normal dönem × 100 | ≤ %18 | %50,2 |
| Hızla Önlenen Duruş Maliyeti | Σ (48 saat gecikmeli duruş − Relay duruşu) × ceza | > 0 | 60.000 $ |
| Otonom Karar Kapsamı | Otonom sipariş / siparişli karar | bilgi | %20 |
| Otonom İsabet / Override | Değiştirilmeyen öneri / toplam karar × 100 | ≥ %85 | denetim izinden |

Karar süresi ve maliyet sapması hedefin dışında kalıyor ve bu dürüstçe raporlanıyor. Karar süresi, R9 nedeniyle daha fazla kararın insana gitmesinden uzuyor. Maliyet sapması ise ucuz deniz yolunun kapalı olmasından kaynaklanıyor.

## 9. Varsayımlar ve sınırlamalar

- Sabit nakliye bedeli her bileşen siparişine ayrı uygulanır (temkinli). Birleşik sevkiyat bu bedeli gerçekte düşürebilir.
- Tedarikçi kapasiteleri bileşen bazında bağımsızdır (veri yapısı böyle).
- Siparişler karar anında verilmiş kabul edilir. Onay süresi (SLA) planlamaya katılmaz, KPI olarak raporlanır.
- Tedarikçi riskleri birbirinden bağımsız varsayılır.
