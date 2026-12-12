# Relay KDS v2 — v1'de bulunan hatalar ve yapılan düzeltmeler

## A. Karar doğruluğunu etkileyen hatalar

| # | v1'deki durum | Etkisi | v2 |
|---|---|---|---|
| 1 | Teslim süresi ile stok ömrü karşılaştırılmıyordu; `daily_stockout_penalty_usd` hiç kullanılmıyordu. | CMP-105 için önerilen plan (SUP-06×70 + SUP-04×7) stok 3. günde bitip SUP-06 5. günde geldiği için **1 gün hat duruşu (60.000 $)** yaratıyordu ve bu ekranda görünmüyordu. CMP-101'in "ekonomik" planı da 1 gün duruş (45.000 $) içeriyordu. | Sürekli zamanlı stok modeli, kesinti süresi ve cezası. Hiçbir başlangıç önerisinde kesinti yok. |
| 2 | Tahsis açgözlü (greedy) sıralamayla yapılıyordu. | Optimum garantisi yoktu. Örneğin CMP-101 "en hızlı" planı (SUP-02×45 + SUP-03×45 = 182.150 $), aynı kesintisizliği 167.900 $'a sağlayan plandan **14.250 $ pahalıydı**. | DP ve tam tarama ile kesin optimum. 3.000+ rastgele senaryoda brute-force ile doğrulandı. |
| 3 | Hedef ihtiyaç `round()` ile hesaplanıyordu. | Python bankacı yuvarlaması yapar (round(2,5) = 2). Kesirli tüketimde **1 adet eksik sipariş** oluşabiliyordu (ör. 140,4 → 140). | Tavan (ceil) ve kayan nokta temizliği. |
| 4 | Kenar çubuğundaki stok/tüketim değerleri yalnızca **seçili** bileşene uygulanıyordu. | TEST 1A'da CMP-101 seçiliyken CMP-105'in artışı portföy tablosunda görünmüyordu; bileşen değiştirince önceki değişiklik kayboluyordu. | Tüm bileşenlerin What-If değerleri kalıcı; her hesap tüm portföyü tutarlı günceller. |
| 5 | `max_budget_overrun_percent_for_auto` ve `override_requires_reason` kullanılmıyordu; kritiklik seviyesi onay kararına girmiyordu. | Veri sözleşmesindeki kurallar koda yansımıyordu (rubrik: kural–kod bütünlüğü). | R6 (maliyet primi), R7/R8 (kritikliğe göre eskalasyon), gerekçe zorunluluğu. |
| 6 | Kriz Masası'na yükselen kararda gerekçe listesinde yönetici limitinin aşıldığı yazmıyordu. | Açıklanabilirlik eksikti. | R1–R8 tablosu; her kuralın değeri, sınırı ve tetiklediği seviye gösteriliyor. |
| 7 | Plan skoru yalnızca birbirine göre normalize ediliyordu (en pahalı plana bölme). | Aynı plan, kıyaslandığı diğer planlara göre farklı puan alabiliyordu. | Parasal ve mutlak amaç: satın alma + beklenen kesinti cezası. |

## B. Arayüz ve açıklanabilirlik hataları

- "14 günlük hedef için ek ihtiyaç" ve "kritik eşik 5 gün" metinleri sabit yazılmıştı; kaydırıcı değişince yanlış oluyordu. Artık canlı değerlerden üretiliyor.
- TEST 1B uyarı metni sabit (hard-coded) yazılmıştı ve rubrikteki hard-coded sonuç yasağıyla çelişiyordu. Kaldırıldı; tüm açıklamalar hesaplanıyor.
- Güvenilirlik ve rota riski sütunlarında `"%.0%"` biçimi geçersizdi. Biçimlendirme düzeltildi.
- Stres testleri birbirinin üzerine biniyordu. Artık her test başlangıç verisinden başlıyor.
- `use_container_width` parametresi yeni Streamlit sürümlerinde kaldırılıyor; kullanımdan çıkarıldı.

## C. Eklenen yetenekler

- 4 plan: En ekonomik, En hızlı, En düşük risk, Dengeli (risk-ayarlı önerilen).
- Liman kesinti süresi kaydırıcısı (revize ETA = orijinal + kesinti) ve yoldaki sevkiyat kredisi.
- Tedarikçi editörü: durum, teslim süresi, risk, sabit nakliye, bileşen bazında kapasite ve birim fiyat.
- 350.000 $ tavanı altında kesin portföy optimizasyonu ve bütçe–kayıp eğrisi.
- İnsan-döngüde işlemler: onay (Kriz Masası için çift onay), red, override, 30 dk geri alma, karar turu ve CSV denetim izi.
- Canlı KPI kartı, As-Is → To-Be diyagramları, canlı yetki matrisi.
- Veri doğrulama raporu ve zenginleştirilmiş veri çıktısı (ham veri değiştirilmeden).
- 630 otomatik test.

## D. v2.1 — Yönetici arayüzü

- Ekran tek sayfaya indirildi: özet göstergeler → aciliyete göre karar listesi → seçili kararın ayrıntısı. Teknik tablolar "Teknik ayrıntı" sekmesine taşındı; karar motoru ve hesaplar değişmedi.
- Başlık koyu temada görünmüyordu, çünkü yazı rengi sabit koyu lacivertti. Artık başlık kendi zemini olan bir bantta ve ürün adı, etkinlik ve ekip isimleri (`relay_team.json`) her temada görünüyor.
- Tüm sabit yazı renkleri kaldırıldı; açık, koyu ve sistem temasında okunurluk temaya bırakıldı. Kenar çubuğundaki zorlanmış koyu zemin de kaldırıldı.
- Tutarlar Türkçe biçimde (167.900 $) ve tarihler "8 Ara" biçiminde gösteriliyor. Yetki gerekçeleri R-kodları yerine sade dille yazılıyor.

## E. v3 — Karar motoru sıfırdan, risk odaklı

**Neden:** v2'de onay kararı ağırlıklı olarak tutara bakıyordu. Bileşenin önemi ve stok aciliyeti yalnızca hat duruşu varsa devreye giriyordu. Tedarikçi güvenilirliği de hiç kullanılmıyordu.

**Kural değişiklikleri (YBS ile kilitlendi):**
- **R9 (yeni):** CRITICAL veya HIGH bileşende stok KRİTİK ya da UYARI ise sipariş en az Yönetici onayı ister. CMP-103 artık otonom değil.
- **Birleşik tedarikçi riski:** 1 − güvenilirlik × (1 − rota riski). R4/R5 eşikleri, beklenen duruş hesabı ve "En düşük risk" planı bu riski kullanır. Örneğin SUP-03'ün riski 0,22 değil 0,314; bu tedarikçiyi kullanan plan artık otonom olamaz.
- **Stok modeli:** Stok eksiye düşmez; stok bitince üretim durur ve kayıp telafi edilmez. Duruş süresi kapalı formla kesin hesaplanır.
- **Portföy kuralı (P1):** Önerilerin toplamı acil bütçeyi aşarsa portföy kararı Kriz Masası'na gider.
- **Stres testleri:** Değerler organizatör JSON'undan okunur (TEST-1A: 13 ve 10); kodda sabit değer yok.

**Motor:**
- **Girdi doğrulama:** Negatif stok, 0–1 dışı risk, otonom limit > yönetici limiti, otonom risk > kriz eşiği, kritik eşik > uyarı eşiği gibi durumlarda motor açık hata verir; yanlış hesap yapmaz.
- **Plan üretimi:** Dört plan, olası tüm sipariş dağılımlarının tam listesinden seçiliyor. Önceki DP ve aday kümesi karışımının yerini tek, açıklaması kolay bir yöntem aldı.
- **En düşük risk planı:** Eşitlikte duruş olasılığına bakıyor; önceden en ucuz plana kayıyordu.
- **Yaklaşık mod:** Çok büyük girdilerde kafes adımı önceden hesaplanıyor ve iyileştirme büyük adımdan küçüğe ilerliyor. 40 milyon olasılıklı bir girdi 0,7 sn'de çözülüyor ve en ucuz plan kesin referansla birebir aynı çıkıyor.
- **Test sırasında bulunup düzeltilen iki hata:**
  - Arama sınırı fonksiyon tanımında sabitleniyordu; sonradan değiştirilemiyordu.
  - Arayüzde R9 gerekçe metni diğer kurallar için de hesaplanıp çöküyordu.

**Arayüz:**
- "Başlangıç verisine göre değişenler" kutusu, her değişiklikten sonra hangi bileşende plan, yetki seviyesi ve tetiklenen kuralların nasıl değiştiğini hesaplayarak gösterir.
- Karar listesinde "Önem: HIGH · Stok: UYARI · duruş riski %14" biçiminde açık etiketler var.
- Stok grafiği sıfırın altına inmiyor.
- Geçersiz girdide hangi kuralın bozulduğunu söyleyen hata mesajı çıkıyor.

**Doğrulama:** 481 otomatik test. Ek olarak, testlerdekinden ayrı 2.000 rastgele senaryoda dört planın her ölçütü bağımsız kaba-kuvvet hesabıyla, 500 senaryoda stok modeli adım adım simülasyonla ve 300 senaryoda vektörel hesap tek tek hesapla karşılaştırıldı. Hiç fark çıkmadı.

## F. v3.1 — Otonom karar gerçekten otonom

- **Sorun:** Motor "Otonom onay" dediği halde arayüz siparişi uygulamak için kullanıcıdan "Otonom siparişi uygula" ya da "Karar turunu çalıştır" düğmesine basmasını bekliyordu. Bu, YBS şablonundaki Seviye 0 tanımıyla ("otomatik aksiyon alır ve loglar") çelişiyordu.
- **Düzeltme:** Seviye 0 kararlar hesaplandığı anda sistem tarafından uygulanıp kayda yazılıyor ve iki düğme kaldırıldı. İnsanın elinde yalnızca 30 dk içinde gerekçeli "Geri al" hakkı var. Aynı karar bir kez uygulanıyor ve geri alınan karar tekrar uygulanmıyor. Öneri değişirse sistem yeniden planlıyor.
- Seviye 1 ve 2 kararları otomatik olarak "ONAY BEKLİYOR" kuyruğuna düşüyor; onay ve red düğmeleri yalnızca bu kararlarda görünüyor.

## G. v3.2 — Yönetici görünümü ve marka

- **Marka:** Relay KDS logosu başlık kartına, kenar çubuğuna ve tarayıcı sekme simgesine eklendi (`assets/`). Başlık, logo ve ekip isimleriyle yeniden tasarlandı; kendi renkleri olduğu için açık ve koyu temada aynı görünür.
- **Renk kuralı (stok günü):** 5 günden az kırmızı, 5–7 gün (dahil) sarı, 7 günden fazla yeşil. Karar listesinin sol şeridinde, gün kutusunda, ayrıntı kutularında ve zaman çizelgesinde aynı kural kullanılıyor.
- **Karar listesi:** Ürün kodu başlık boyutunda. Altında önem ve stok durumu renkli etiketlerle gösteriliyor. "SUP-02×40" yerine "✈️ 40 adet · Hava" biçiminde renkli taşıma etiketleri var.
- **Karar ayrıntısı:** Yeniden düzenlendi:
  - Dört renkli gösterge: stok biter, hiçbir şey yapılmazsa duruş, olası kayıp, Relay önerisi.
  - Sıralı teslimat tablosu.
  - Stok bitişi ve teslimatları gösteren zaman çizelgesi.
  - "Relay önerisi ve en ucuz seçenek" karşılaştırması (yeşil daha iyi, kırmızı daha kötü).
- **Yetki kontrolü:** Düz metin yerine her ölçüt tek satırda gösteriliyor; değer ve sınır yan yana, sınır içindeyse yeşil "GÜVENDE", aşıldıysa kırmızı "AŞILDI → Yönetici onayı". Tutar ve risk satırları, kararı belirleyen sınırı gösterecek şekilde birleştirildi.
- **Yazı:** Inter yazı tipi ve kalın ağırlıklar kullanılıyor; tekrarlayan açıklamalar kaldırıldı. Stok grafiği açılır bölüme taşındı.
