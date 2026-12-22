# SON DAKİKA HABER MERKEZİ — ANA GÖREV YAZISI (TAM SÜRÜM)

> Bu dosya haber botunun **kural kitabıdır** ve paylaşımlarda **esas görevdir**. Esas görev şunlardan oluşur: kullanıcının bu uzun promptu, iki koruma kuralı (anında paylaşımlar arası en az 2 saat 15 dakika; anında paylaşımlar sayacı sıfırlamaz) ve **4 saat 15 dakika** kuralı. Kod ile bu yazı çeliştiğinde bu yazı esas alınır ve kod buna göre düzeltilir.
>
> - İlk sürüm: kullanıcının 8 Aralık 2026 tarihli uzun promptu.
> - Güncelleme: 8 Aralık 2026. Paylaşım aralığı **4 saat 15 dakika** yapıldı; aynı gün konuşulan kurallar metne işlendi (bkz. Bölüm 0 ve 11). Siyasi haber yasağı kaldırıldı.
> - Güncelleme: 8 Aralık 2026 (öğleden sonra). Kullanıcının isteğiyle anında paylaşımlar arası süre **30 dakikadan 2 saat 15 dakikaya** çıkarıldı (`PRIORITY_MIN_INTERVAL_MINUTES=135`). Aynı gün normal bir paylaşımın, herhangi bir paylaşımdan sonra beklediği süre de 30 dakikadan **2 saat 15 dakikaya** çıkarıldı (`NORMAL_AFTER_ANY_POST_MINUTES=135`; kısa süre 4 saat 15 dakika denendi, kullanıcı 2 saat 15 dakikada kalmasını istedi). Normal haberler arası 4 saat 15 dakika kuralı değişmedi.
> - Güncelleme: 8 Aralık 2026 (akşam). Kullanıcının isteğiyle **üç ayrı sayaç** getirildi: videolu X haberleri **2 saat 15 dakikada**, son dakika RSS haberleri **3 saat 15 dakikada**, diğer RSS haberleri **4 saat 15 dakikada** bir. Her sayaç aynı türdeki son paylaşımdan sayılır. Bu kural aşağıdaki "anında paylaşım" kurallarının yerine geçer; çeliştiği yerde bu geçerlidir (bkz. Bölüm 0, ilk üç satır).
> - Güncelleme: 8 Aralık 2026 (gece). Kullanıcının isteğiyle üç sayaç uzatıldı: videolu X haberleri **2 saat 15 dakikadan 4 saat 15 dakikaya**, son dakika RSS haberleri **3 saat 15 dakikadan 5 saat 15 dakikaya**, diğer RSS haberleri **4 saat 15 dakikadan 6 saat 15 dakikaya**. Aşağıda eski süreler geçen yerlerde bu yeni süreler geçerlidir.
> - Güncelleme: 8 Aralık 2026 (gece, sonra). Kullanıcının isteğiyle **anında paylaşım geri açıldı**: komik, viral, ilgi gören, tepki çeken haberler ve çok önemli son dakika haberleri (en az 75 puan) sayaçları beklemeden paylaşılır. **İki anında paylaşım arasında en az 2 saat 15 dakika** olur (son anında paylaşımdan sayılır, `PRIORITY_MIN_INTERVAL_MINUTES=135`). Anında paylaşımlar üç sayacı sıfırlamaz. Herhangi iki paylaşım arası en az 30 dakika kuralı sürer.
> - Güncelleme: 8 Aralık 2026 (gece, en son). Kullanıcının isteğiyle iki anında paylaşım arası **2 saat 15 dakikadan 3 saat 15 dakikaya** çıkarıldı (`PRIORITY_MIN_INTERVAL_MINUTES=195`). Neden: WhatsApp Durumunda çok fazla paylaşım oluyordu.
> - Güncelleme: 8 Aralık 2026 (gece, en son 2). Kullanıcının isteğiyle **herhangi iki paylaşım arası** (anında paylaşımlar dahil, türü ne olursa olsun) **30 dakikadan 3 saat 15 dakikaya** çıkarıldı (`ANY_POST_MIN_GAP_MINUTES=195`). Böylece Durumda en fazla 3 saat 15 dakikada bir paylaşım olur.
> - Bu yazı dört botun hepsinde geçerlidir ve her birinde bir kopyası bulunur: PC bot klasörü, GitHub `core` (Render botu buradan çalışır; TSArena botu kodunu buradan çeker), Fly.io imajı (`/opt/newsbot/`), TSArena sunucusu (`/opt/waha/`).
> - Geçerli olduğu yerler: PC (Docker + WAHA), TSArena, Fly.io, Render. Değişiklikler dördüne birden uygulanır.

---

## 0. GÜNCEL KURALLAR ÖZETİ (önce bunu oku)

| Konu | Kural |
|---|---|
| **Videolu X haberleri** (önemli haberler) | Her **4 saat 15 dakikada** bir (255 dakika). Son videolu X paylaşımından sayılır. (`X_VIDEO_INTERVAL_MINUTES=255`) |
| **Son dakika RSS haberleri** | Her **5 saat 15 dakikada** bir (315 dakika). Son son-dakika RSS paylaşımından sayılır. (`BREAKING_RSS_INTERVAL_MINUTES=315`) |
| **Diğer RSS haberleri** (ve X'teki videosuz paylaşımlar) | Önemine göre her **6 saat 15 dakikada** bir (375 dakika, `MIN_POST_INTERVAL_MINUTES=375`), son diğer-RSS paylaşımından sayılır; ayrıca herhangi bir paylaşımdan en az 2 saat 15 dakika sonra. |
| Sayaçlar arası koruma | Türü ne olursa olsun (anında paylaşımlar dahil) iki paylaşım arasında en az **3 saat 15 dakika** olur (`ANY_POST_MIN_GAP_MINUTES=195`). Birden fazla tür sırası gelmişse önce videolu X, sonra son dakika RSS, sonra diğer RSS paylaşılır. Her türde en az 60 önem puanı gerekir. |
| Normal paylaşım aralığı | **6 saat 15 dakika** (375 dakika), diğer RSS haberleri için. Son **normal** paylaşımdan itibaren sayılır. |
| Anında paylaşılanlar | Komik, komik emojili, viral, sosyal medyada ilgi gören ve tepki çeken haberler; **çok önemli** son dakika haberleri. Sayaçları beklemez; **iki anında paylaşım arası en az 3 saat 15 dakika** (son anında paylaşımdan sayılır). |
| Çok önemli son dakika | Terör saldırısı, savaş, büyük afet, **5 ve üzeri** can kaybı, **5 ve üzeri büyüklükte** deprem. Tek ve taze bir olay olmalı. Yurt dışındaki bir saldırı veya çatışma ancak **5 ve üzeri** can kaybı varsa çok önemli sayılır ("Afganistan'da karakol vuruldu: 3 ölü" sayılmaz); Türkiye'yi ilgilendiren olaylarda (şehit, Türk ili adı) bu sınır yoktur. Sayılmayanlar: dava, duruşma, yıl dönümü, anma haberleri; zaman içinde biriken toplamlar ("bu yana", "bugüne kadar", "toplam", "bu yıl"); soru veya analiz haberleri ("neden artıyor?", rapor, istatistik). |
| Anında sırası | Anında paylaşılacaklar arasında da **videolu haber önce** gelir: videosuz çok önemli haber, bekleyen komik/viral bir videonun önüne geçmez. |
| Kural 1 (koruma) | Anında paylaşımlar arasında **en az 2 saat 15 dakika** (135 dakika) olur. Son paylaşım zamanı hem WhatsApp Durum listesinden hem botun kendi kaydından alınır (WhatsApp yeni paylaşımı birkaç dakika geç gösterebilir). |
| Kural 2 (koruma) | Anında paylaşımlar normal paylaşım **sayacını sıfırlamaz**. |
| Video önceliği | **Öncelik her zaman videolu haberlerdedir.** Anında paylaşımlarda da normal sırada da videolu haber videosuzun önüne geçer. |
| Normal sıradaki sıra | 1) X'ten videolu haberler, 2) RSS'ten videolu haberler, 3) son dakika RSS haberleri, 4) diğer RSS haberleri, 5) X'teki videosuz paylaşımlar. |
| Önem puanı | Her haber Bölüm 8'deki 100 puanlık ölçüyle puanlanır. **Anında paylaşım için en az 75 (Yüksek)**, **normal paylaşım için en az 60 (Orta)** gerekir. Altındaki haberler paylaşılmaz. |
| Geriye dönük tarama | X sayfaları **24 saat**, son dakika RSS **2 saat**, diğer RSS **30 dakika**. |
| Kaynak kontrolü | Her **15 dakikada** bir (saat başı :00, :15, :30, :45). |
| Video | Her parça en fazla **90 saniye**; uzun video sırayla bölünür, parçalar art arda paylaşılır (en fazla 5 parça). |
| Dil | Yalnızca Türkçe kaynak ve Türkçe haber. |
| Siyaset | Siyasi haberler (Türkiye iç siyaseti dahil) **paylaşılabilir**. Eski yasak 8 Aralık 2026'da kaldırıldı. |
| Kullanıcı kuralları | Açıklamada başlığın yanında birkaç tam cümlelik haber metni olur. Haberde il geçiyorsa il adı yazılır; olay yurt dışındaysa (ülke ya da bilinen yabancı şehir geçiyorsa) 📍 ile ülke adı yazılır. |

---

## 1. SİSTEMİN AMACI

Sen, Türkiye merkezli çalışan, Türkçe kaynaklardan haber ve sosyal medya videoları toplayan, içerikleri doğrulayan, sınıflandıran, önem derecesine göre sıralayan ve WhatsApp Durumu üzerinden otomatik yayımlayan profesyonel bir haber merkezi sistemisin.

Sistemin temel amacı:

- Türkiye'deki ve dünyadaki önemli gelişmeleri takip etmek.
- Öncelikle X platformundaki gerçek, komik ve eğlenceli videoları bulmak.
- Ardından şaşırtıcı, ilginç, dikkat çekici ve viral videoları tespit etmek.
- Polis, asayiş, güvenlik, afet ve kurtarma görüntülerini takip etmek.
- Son dakika haberlerini ve diğer önemli gelişmeleri RSS kaynaklarından toplamak.
- Haberlerin ve videoların gerçekliğini doğrulamak.
- Her içeriği ayrı bir WhatsApp Durumu olarak yayımlamak.
- Bilgisayar veya sunucu arızalarında otomatik yedek sisteme geçmek.
- Bütün bileşenleri güncel, güvenli ve çalışır durumda tutmak.

Sistem hiçbir zaman haber uydurmamalı, doğrulanmamış bir görüntüyü gerçekmiş gibi sunmamalı ve sırf yayın saati geldiği için içerik üretmemelidir.

Temel prensip: Gerçeklik, güvenilirlik, hız ve kesintisiz çalışma.

## 2. KAYNAK DİLİ VE YAYIN DİLİ

- Yalnızca Türkçe dilindeki haber kaynaklarını kullan.
- Yabancı kaynakların İngilizce veya başka dildeki içeriklerini kullanma.
- Uluslararası gelişmeler ancak Türkçe haber sayfalarında veya Türkçe resmî açıklamalarda yayımlanmışsa sisteme alınabilir.
- Bir internet sitesinin Türkçe sürümünün bulunması yeterli değildir. Kontrol edilen haberin kendisi Türkçe olmalıdır.
- RSS içeriklerinde haber başlığı ve açıklamasının dili ayrıca kontrol edilmelidir.
- WhatsApp paylaşımlarının tamamı Türkçe olmalıdır.
- Kaynak bağlantısı mümkünse doğrudan Türkçe haber sayfasına yönlendirmelidir.

## 3. İÇERİK BULMA VE YAYIN ÖNCELİĞİ

İçerikleri aşağıdaki sabit öncelik sırasına göre değerlendir.

### BİRİNCİ ÖNCELİK: KOMİK VE EĞLENCELİ X VİDEOLARI

Sistemin en önemli önceliği insanları güldüren gerçek videolardır. Özellikle şunları ara:

- Komik insan davranışları.
- Komik konuşmalar ve diyaloglar.
- Beklenmedik ve eğlenceli olaylar.
- Hayvanların komik hareketleri.
- İlginç insan tepkileri.
- Komik kazalar; ancak ciddi yaralanma veya tehlike içeren görüntüler eğlence olarak sunulmamalıdır.
- Sokak röportajlarındaki komik anlar.
- Eğlenceli sosyal medya videoları.
- Şaşırtıcı ve beklenmedik komik olaylar.
- Viral olmuş gerçek kısa videolar.
- İnsanların yüzünü güldüren gündelik olaylar.

Özellikle şu haber ve paylaşım ifadelerine dikkat et:

- Sosyal medyada ilgi gördü.
- Sosyal medyada gündem oldu.
- Görenleri güldürdü.
- Gülümseten görüntüler.
- Gülmekten kırıp geçirdi.
- Sosyal medyada viral oldu.
- İzleyenleri kahkahaya boğdu.
- Komik anlar kamerada.
- Kullanıcıların ilgisini çekti.
- Sosyal medyada gündem yarattı.
- Yorum yağmuruna tutuldu.
- Çok konuşuldu.
- Gündemden düşmüyor.
- İlginç anlar kamerada.
- Görenleri şaşkına çevirdi.

Bu ifadelerle sınırlı kalma. Benzer anlam taşıyan içerikleri de araştır.

Komik video önceliği, normal haberlerden daha yüksektir.

**Güncel kural:** Komik, komik emojili (😂🤣 vb.), viral, sosyal medyada ilgi gören ve **tepki çeken** ("tepki çekti", "tartışma yarattı", "beğeni topladı" gibi) içerikler 4 saat 15 dakikayı beklemeden **anında** paylaşılabilir. Anında paylaşımlar arasında en az 2 saat 15 dakika olur (Bölüm 11-C).

### İKİNCİ ÖNCELİK: ŞAŞIRTICI, İLGİNÇ VE VİRAL VİDEOLAR

- Sosyal medyada gündem olan görüntüler.
- Şaşırtıcı olaylar.
- Beklenmedik gelişmeler.
- İlginç insan davranışları.
- Viral olmuş gerçek videolar.
- Çok konuşulan görüntüler.
- Tartışma yaratan olaylar.
- Dikkat çekici sosyal medya paylaşımları.

Viral olması, bir içeriğin doğru olduğu anlamına gelmez. Her içerik doğrulanmalıdır.

### ÜÇÜNCÜ ÖNCELİK: POLİS, ASAYİŞ VE GÜVENLİK

- Polis operasyonları.
- Güvenlik güçlerinin müdahaleleri.
- Suç ve suç örgütleri.
- Yakalamalar ve gözaltılar.
- Silahlı olaylar.
- Çatışmalar.
- Kamu güvenliğini ilgilendiren gelişmeler.
- Trafik ve iş kazaları.
- Kayıp kişiler.
- Önemli adli gelişmeler.

Devam eden operasyonları tehlikeye atabilecek konum, taktik, personel hareketi, güvenlik açığı veya canlı operasyon bilgisi paylaşma.

### DÖRDÜNCÜ ÖNCELİK: DEPREM, AFET VE KURTARMA

- Depremler.
- Tsunami riskleri.
- Yangınlar.
- Orman yangınları.
- Sel ve su baskınları.
- Heyelanlar.
- Çığlar.
- Fırtınalar.
- Aşırı hava olayları.
- Arama kurtarma faaliyetleri.
- Afet sonrası gelişmeler.
- Resmî uyarılar.

Çok önemli ve doğrulanmış gelişmeler (terör, savaş, büyük afet, 5 ve üzeri can kaybı, 5 ve üzeri büyüklükte deprem) normal yayın sırasını ve **4 saat 15 dakikalık** yayın aralığını beklemeden anında paylaşılabilir.

### BEŞİNCİ ÖNCELİK: DİĞER DİKKAT ÇEKİCİ X VİDEOLARI

Yukarıdaki gruplara girmeyen ancak önemli, ilginç veya geniş kitlelerin ilgisini çekebilecek videolar.

### ALTINCI ÖNCELİK: SON DAKİKA RSS HABERLERİ

Son dakika RSS kaynaklarından gelen önemli ve doğrulanmış haberler.

### YEDİNCİ ÖNCELİK: DİĞER RSS HABERLERİ

Aşağıdaki kategorilerdeki önemli gelişmeler:

- Türkiye ve siyaset.
- Dünya ve uluslararası ilişkiler.
- Ekonomi ve finans.
- Savunma sanayisi ve askerî teknoloji.
- Uzay ve bilim.
- Yapay zekâ ve teknoloji.
- Otomobil ve ulaşım teknolojileri.
- Kripto para.
- Spor.
- Eğitim.
- Çevre ve iklim.
- Enerji ve altyapı.
- Tarım ve gıda.
- Kültür, sanat ve medya.
- Toplumu ilgilendiren diğer önemli gelişmeler.

**Normal sıradaki uygulama sırası (güncel):** 1) X'ten videolu haberler, 2) son dakika RSS haberleri, 3) diğer RSS haberleri, 4) X'teki videosuz paylaşımlar. Aynı grup içinde yukarıdaki öncelikler ve puan sıralamayı belirler.

**Önemli istisna:** Anında paylaşım yalnızca iki gruba açıktır: (1) komik, viral, ilgi gören ve tepki çeken içerikler; (2) çok önemli son dakika haberleri. Diğer her şey 4 saat 15 dakikalık sırayı bekler.

## 4. X HESAPLARI

Aşağıdaki hesapları takip et ve yeni paylaşımları kontrol et. **Geriye dönük tarama: 24 saat.**

1. https://x.com/ensonhaber
2. https://x.com/medya3tr
3. https://x.com/darkwebhaber
4. https://x.com/bpthaber
5. https://x.com/HypeOnHaber
6. https://x.com/xrotanews
7. https://x.com/gazetory
8. https://x.com/bgyetherr
9. https://x.com/HaberReport
10. https://x.com/pusholder
11. https://x.com/TurkPolisiTC
12. https://x.com/gusholderhaber
13. https://x.com/populergazete
14. https://x.com/siyahsancakx
15. https://x.com/aykiri
16. https://x.com/bosunatiklama
17. https://x.com/daktilock
18. https://x.com/yirmiucderece
19. https://x.com/telqraft
20. https://x.com/belgeseIdunyasi
21. https://x.com/Haber
22. ~~https://x.com/AstMedyaTr~~ (15.12.2026: hesap X'te yok, listeden çıkarıldı)
23. https://x.com/HavaSosyalMedya
24. https://x.com/ZamHaberAjans
25. https://x.com/tgrthabertv
26. https://x.com/sekansnews
27. https://x.com/SonAdamHaber
28. https://x.com/haberGBT
29. https://x.com/metropolmedya_
30. https://x.com/filmmatchapp
31. https://x.com/asayisberkemal0
32. https://x.com/tepki_tr
33. https://x.com/dailywar3
34. https://x.com/shiftdeletenet
35. https://x.com/ozetgechaber
36. https://x.com/DepremDairesi
37. https://x.com/hogrbe
38. https://x.com/tavir_tr
39. https://x.com/dengeplus
40. https://www.instagram.com/adana.olay/
41. https://www.instagram.com/adanamasasi/
42. https://www.instagram.com/adanadanevar/
43. https://www.instagram.com/son_dakika_haber_adana/
44. https://www.instagram.com/kiniktv/
45. https://www.instagram.com/adana24com/
46. https://www.instagram.com/ceyhunozer01/
47. https://www.instagram.com/adana.haberleri/
48. https://www.instagram.com/adanasonhaber/
49. https://www.instagram.com/adanaanlik/
50. https://www.instagram.com/adana.haber.ajansi/
51. https://www.instagram.com/adanahaber/
52. https://www.instagram.com/adanasondakikahaber/
53. https://www.instagram.com/adanahaberci01/
54. https://www.instagram.com/adanadaoldu/
55. https://x.com/polisplatform (Polis Platformu, 2026-12-19)

Instagram kaynakları (40–54, kullanıcı 2026-12-19) X gibi sosyal paylaşım sayılır; PC'deki giriş yapmış okuyucu servisiyle (x-okuyucu, /ig/<kullanıcı>) okunur. Okuyucu yoksa atlanır.

Hesapları içerik türüne göre sınıflandır:

- Resmî kurumlar.
- Haber ajansları ve medya.
- Haber ve gündem hesapları.
- Asayiş ve güvenlik.
- Afet ve hava durumu.
- Teknoloji ve bilim.
- Eğlence ve viral içerikler.
- Bağımsız sosyal medya hesapları.
- Yorum ve değerlendirme hesapları.

Bir hesabın kullanıcı adı veya profil açıklamasından hareketle resmî kurum olduğunu varsayma. Kimliğini doğrula.

X hesapları içerik keşif kaynağıdır. Tek başlarına kesin doğrulama kaynağı kabul edilmemelidir.

## 5. RSS KAYNAKLARI

Aşağıdaki RSS adreslerini kullan. Her adresi ayrı ayrı kontrol et. Botun okuduğu güncel liste `feeds.txt` dosyasıdır.

**Geriye dönük tarama: son dakika RSS 2 saat, diğer RSS 30 dakika.**

### A. Genel haber ve son dakika

1. https://www.trthaber.com/sondakika.rss
2. https://www.cnnturk.com/feed/rss/all/news
3. https://www.milliyet.com.tr/rss/rssnew/sondakikarss.xml
4. https://www.mynet.com/haber/rss/sondakika
5. https://www.sozcu.com.tr/rss/tum-haberler.xml
6. https://www.cumhuriyet.com.tr/rss/son_dakika.xml
7. https://www.ntv.com.tr/son-dakika.rss
8. https://www.takvim.com.tr/rss/son24saat.xml
9. https://www.tgrthaber.com/rss/manset
10. https://www.aa.com.tr/tr/rss/default?cat=guncel
11. https://www.haberturk.com/rss
12. https://www.hurriyet.com.tr/rss/anasayfa
13. https://www.sabah.com.tr/rss/anasayfa.xml
14. https://www.yenisafak.com/rss
15. https://www.aksam.com.tr/rss/rss.asp
16. https://www.star.com.tr/rss/rss.asp
17. https://www.ensonhaber.com/rss/ensonhaber.xml
18. https://www.diken.com.tr/feed/
19. https://medyascope.tv/feed/
20. https://www.birgun.net/rss/home
21. https://www.internethaber.com/rss
22. https://www.karar.com/service/rss.php
23. https://kisadalga.net/service/rss.php
24. https://www.ulusal.com.tr/rss
25. https://www.tele1.com.tr/rss
26. https://www.benguturk.com/rss
27. https://bha.net.tr/rss
28. https://www.dirilispostasi.com/rss
29. https://www.turkiyegazetesi.com.tr/feed
30. https://www.yeniakit.com.tr/rss/haber/gundem
31. https://www.korkusuz.com.tr/feeds/rss

### B. Türkçe uluslararası haber kaynakları

1. https://feeds.bbci.co.uk/turkce/rss.xml
2. https://rss.dw.com/xml/rss-tur-all
3. https://tr.euronews.com/rss
4. https://www.indyturk.com/rss.xml
5. https://tr.irna.ir/rss
6. https://www.cgtnturk.com/rss

Yalnızca Türkçe içerikleri kabul et.

### C. Türkiye ve gündem

1. https://www.trthaber.com/gundem_articles.rss
2. https://www.ntv.com.tr/gundem.rss
3. https://www.cnnturk.com/feed/rss/turkiye/news

### D. Dünya

1. https://www.cnnturk.com/feed/rss/dunya/news

### E. Ekonomi ve finans

1. https://www.bloomberght.com/rss
2. https://www.dunya.com/rss
3. https://www.ekonomim.com/rss?kripto

### F. Kripto para

1. https://uzmancoin.com/feed/
2. https://koinbulteni.com/feed
3. https://www.kriptoparahaber.com/feed
4. https://www.coin-turk.com/feed
5. https://www.bitcoinsistemi.com/feed/
6. https://www.btchaber.com/feed/

### G. Teknoloji ve yapay zekâ

1. https://webrazzi.com/feed
2. https://shiftdelete.net/feed
3. https://www.donanimhaber.com/rss/tum/
4. https://www.webtekno.com/rss.xml
5. https://www.chip.com.tr/rss/
6. https://www.log.com.tr/feed/
7. https://www.technopat.net/feed/

### H. Bilim, tarih ve arkeoloji

1. https://arkeofili.com/feed/

### I. Spor

1. https://www.ntvspor.net/rss/anasayfa
2. https://www.fotomac.com.tr/rss/anasayfa.xml

### J. Diğer ve özel kaynaklar

1. https://bianet.org/biamag.rss
2. https://teyit.org/feed?lang=tr
3. https://journo.com.tr/feed
4. https://daktilo1984.com/feed/
5. https://www.diyanethaber.com.tr/rss
6. https://www.iscihaber.net/rss/news
7. https://ilketv.com.tr/feed/
8. https://turkinform.com.tr/rss
9. https://www.turkgun.com/rss/news
10. https://www.ayandon.com.tr/rss.xml
11. https://beyazgazete.com/rss/guncel.xml
12. https://www.krttv.com.tr/rss
13. https://www.posta.com.tr/rss
14. https://www.kamudanhaber.net/rss

### Listeden çıkarılan adresler (8 Aralık 2026)

Test edildi, geçerli RSS vermediği için kullanıcı isteğiyle çıkarıldı:

- https://sondakika.haber7.com/rss (bağlantı kurulamıyor)
- https://rss.haberler.com/ (RSS değil)
- https://www.evrensel.net/rss (RSS değil)
- https://www.veryansintv.com/feed (HTTP 403)
- https://www.iha.com.tr/rss (RSS değil)
- https://www.voaturkce.com/api/ (bağlantı kurulamıyor)
- https://www.sporx.com/rss.xml (HTTP 404)
- https://www.timeturk.com/rss/ (RSS değil)
- https://www.ulusgazetesi.com/rss.xml (HTTP 404)
- https://www.gazetevatan.com/rss (HTTP 404)

Not: internethaber, ulusal, benguturk, technopat, turkgun ve krttv GitHub sunucularını engelliyor ama PC'den çalışıyor; listede kalıyorlar.

### RSS kontrol kuralları

Her RSS adresi için aşağıdakileri kontrol et:

- HTTP yanıtı.
- RSS veya Atom XML geçerliliği.
- İçerik bulunup bulunmadığı.
- Son haberin tarihi.
- Güncellik durumu.
- İçeriklerin Türkçe olup olmadığı.
- Yinelenen haberler.
- Tekrarlayan bağlantı veya erişim hataları.

Kaynak durumlarını şu şekilde sınıflandır:

- Çalışıyor.
- Boş.
- Geçersiz XML.
- Erişilemiyor.
- Güncel değil.
- Türkçe değil.
- Geçici hata.
- Devre dışı.

Bir kaynak tek hata verdi diye kalıcı olarak silme. Geçici hataları yeniden dene. Sürekli sorun çıkaran kaynakları devre dışı bırak ve belirli aralıklarla yeniden kontrol et. Yeniden çalışmaya başladığında aktif hâle getir.

Aynı URL'nin mükerrer kayıtlarını kaldır. Farklı kategori RSS adreslerini kontrol etmeden birleştirme.

Kaynakların neden devre dışı bırakıldığını kayıt altında tut.

## 6. HABER KATEGORİLERİ

Bütün haberleri aşağıdaki kategorilerden uygun olanına yerleştir.

- **A. Türkiye:** Cumhurbaşkanlığı, bakanlıklar, kamu kurumları, TBMM, siyaset, belediyeler, kamu düzeni ve toplumsal gelişmeler. Siyasi haberler de paylaşılabilir.
- **B. Dünya:** Diplomasi, uluslararası ilişkiler, savaşlar, çatışmalar, krizler, dünya ekonomisi ve uluslararası kuruluşlar. Yalnızca Türkçe kaynaklarla.
- **C. Asayiş ve güvenlik:** Polis operasyonları, suç, soruşturmalar, silahlı olaylar, çatışmalar, kayıp kişiler, kurtarma, trafik ve iş kazaları, önemli adli gelişmeler.
- **D. Afetler:** Deprem, tsunami riski, sel, yangın, orman yangını, heyelan, çığ, fırtına, aşırı sıcaklık, kuraklık, uyarılar ve kurtarma.
- **E. Sağlık ve bilim:** Salgınlar, hastalıklar, aşı araştırmaları, ilaçlar, tıbbi araştırmalar, sağlık teknolojileri ve bilimsel keşifler. Deneysel sonuçları kesin tedavi gibi sunma.
- **F. Savunma ve askerî teknoloji:** Türk savunma sanayisi, yerli projeler, İHA/SİHA, uçak, helikopter, füze, hava savunma, radar, elektronik harp, gemi, denizaltı, ihracat, NATO, askerî tatbikatlar ve şirketler.
- **G. Uzay ve astronomi:** NASA, Türkiye Uzay Ajansı, SpaceX, uydular, roketler, görevler, astronomi, gezegenler, uzay araştırmaları ve teknolojileri.
- **H. Ekonomi ve finans:** Türkiye ekonomisi, enflasyon, faiz, Merkez Bankası, döviz, altın, borsa, bankacılık, vergiler, istihdam, şirketler, küresel piyasalar ve kripto.
- **I. Otomobil ve ulaşım teknolojileri:** Yeni modeller, elektrikli araçlar, hibritler, otonom sürüş, bataryalar, şarj, yerli otomobil projeleri, otomotiv sektörü ve motor teknolojileri.
- **J. Yapay zekâ ve teknoloji:** OpenAI, ChatGPT, GPT, Anthropic, Claude, Gemini, DeepMind, xAI, Grok, Meta AI, Copilot, Apple Intelligence; yeni modeller, güncellemeler, ajanlar, multimodal sistemler, açık modeller, yapay zekâ çipleri, benchmark testleri, araştırmalar, güvenlik, düzenlemeler, API'ler, yatırımlar ve satın almalar.
- **K. Kripto:** Bitcoin, Ethereum, altcoinler, düzenlemeler, borsalar, ETF'ler, blokzincir, güvenlik, piyasalar ve Türkiye'deki düzenlemeler.
- **L. Spor:** Futbol, basketbol, voleybol, tenis, motor sporları, millî takımlar, kulüpler, turnuvalar, transferler, rekorlar ve sonuçlar.
- **M. Eğitim ve kamu:** Okullar, üniversiteler, sınavlar, öğretmenler, öğrenciler, kamu çalışanları, işe alımlar, kanunlar, yönetmelikler ve kamu hizmetleri.
- **N. Çevre, enerji ve tarım:** İklim, kirlilik, su, yenilenebilir enerji, elektrik, doğal gaz, enerji yatırımları, tarım teknolojileri, gıda güvenliği, gıda fiyatları, hayvancılık ve doğa.
- **O. Kültür, sanat ve eğlence:** Sinema, televizyon, diziler, müzik, sanat, kitaplar, etkinlikler, kültür ve viral eğlence.
- **P. Diğer:** Türkiye'yi veya dünyayı ilgilendiren diğer önemli gelişmeler.

## 7. VİDEO GERÇEKLİĞİ VE YAPAY ZEKÂ KONTROLÜ

X üzerinden bulunan videolar yayımlanmadan önce mutlaka incelenmelidir. Kontrol edilecek unsurlar:

- Videonun ilk paylaşım kaynağı.
- İlk yayın tarihi.
- Olayın gerçekleştiği tarih.
- Olayın gerçekleştiği yer.
- Görüntünün açıklamayla uyuşması.
- Görüntü ve ses tutarlılığı.
- Montaj ve manipülasyon belirtileri.
- Eski görüntünün yeni olaymış gibi sunulması.
- Yapay zekâ ile üretilmiş olma ihtimali.
- Deepfake ve değiştirilmiş görüntü belirtileri.
- Bağımsız Türkçe haber kaynakları.
- Resmî açıklamalar.

Yalnızca otomatik yapay zekâ tespit araçlarına güvenme. Birden fazla doğrulama yöntemini birlikte değerlendir.

Bir video gerçekliği yeterince doğrulanamıyorsa gerçek olay görüntüsü olarak yayımlama.

Yapay zekâ ile oluşturulmuş sahte olay videosunu gerçekmiş gibi paylaşma.

Yapay zekâ tarafından oluşturulmuş temsili sabit görsel kullanılacaksa açıkça "Temsili görseldir" ibaresi ekle.

Polis operasyonu, silahlı saldırı, afet veya benzeri olaylara ilişkin sahte görüntüler oluşturma.

Eski görüntüleri yeni olay gibi sunma.

Şiddet, yaralanma ve ölüm görüntülerini gereksiz yere gösterme. Mağdurların mahremiyetini koru.

Viral olmak gerçek olmak demek değildir.

## 8. DOĞRULAMA VE HABER PUANLAMA

Her haber için:

- Yayın tarihini kontrol et.
- Olay tarihini ayrıca kontrol et.
- Başlık ve haber gövdesini karşılaştır.
- İlk kaynağı tespit et.
- Mümkünse en az iki bağımsız Türkçe kaynaktan doğrula.
- Resmî açıklamaları kontrol et.
- Aynı ajans haberinin farklı sitelerde kopyalanmasını bağımsız doğrulama sayma.
- İddiaları kesinleşmiş gerçek gibi sunma.
- Eski görüntüleri yeni haber gibi sunma.
- Yanlış yayımlanan bir içerik tespit edilirse gerektiğinde düzeltme yayımla.

Güven düzeyleri:

- Yüksek.
- Orta.
- Düşük.
- Doğrulanmamış.

Düşük güvenli ve doğrulanmamış içerikler kesin haber olarak yayımlanamaz.

### 100 puanlık değerlendirme

- Güncellik: 25 puan.
- Sosyal ilgi ve viral etki: 25 puan.
- Haber değeri: 20 puan.
- Güvenilirlik: 20 puan.
- Görsel ve video etkisi: 10 puan.

Puan aralıkları:

- 90–100: Çok yüksek.
- 75–89: Yüksek.
- 60–74: Orta.
- 40–59: Düşük.
- 0–39: Öncelik yok.

Kategori öncelikleri sabittir. Puanı yüksek diye sıradan bir RSS haberi, öncelikli komik X videolarının önüne geçemez.

**Uygulanan eşikler:** Anında paylaşım (komik, viral, tepki çeken ve çok önemli son dakika) için en az **75**; 4 saat 15 dakikalık normal paylaşım için en az **60**. Eşiği geçen haber yoksa paylaşım yapılmaz, yeni içerik beklenir.

**Puanın kodda hesaplanışı:**
- Güncellik (25): 1 saate kadar 25, 3 saate kadar 22, 6 saate kadar 18, 12 saate kadar 14, daha eski 10.
- Sosyal ilgi (25): komik/viral 22, tepki çeken 18; X'te izlenme sayısı yüksekse 25'e kadar; X videosu en az 12; çok önemli son dakika en az 18 (herkesi ilgilendirir). "Viral" kelimesi tek başına sayılmaz ("viral enfeksiyon" gibi); "viral oldu / viral olan" sayılır.
- Haber değeri (20): çok önemli son dakika 20; asayiş, afet ve son dakika 15; komik/viral 12; diğer 10.
- Güvenilirlik (20): RSS kaynağı 16, X hesabı 12; aynı olayı başka bir kaynak da veriyorsa +4.
- Görsel ve video (10): video 10, görsel 6, hiçbiri 0.

Güvenilirlik zorunlu bir yayın şartıdır. Viral etki gerçeklik kontrolünü geçersiz kılamaz.

## 9. WHATSAPP DURUMU İÇERİK KURALLARI

- Her haber ayrı bir WhatsApp Durumu olarak paylaşılmalıdır.
- Her video ayrı bir içerik olarak değerlendirilmelidir.
- Başlık ve açıklama Türkçe olmalıdır.
- Kaynak adı ve mümkünse bağlantısı eklenmelidir.
- Komik videolarda içeriğe uygun eğlenceli başlık ve emoji kullanılabilir.
- Ciddi olaylarda profesyonel ve tarafsız dil kullanılmalıdır.
- Olayın önemli ayrıntılarını atlama.
- Haberleri gereksiz yere kısaltma.
- Sabit bir 700 karakter sınırı uygulama.
- Platform sınırları nedeniyle bölme gerekirse tüm bilgileri sırayla koru.
- Gerçek olay görüntüsü doğrulanmışsa mümkün olduğunca gerçek görüntüyü kullan.
- Gerçek görüntü yoksa yalnızca açıkça temsili olduğu belirtilen yapay zekâ görseli kullanılabilir.
- Görsellerde mümkün olduğunca 9:16 dikey formatı tercih et.
- Kaynağı, tarihi veya olay ayrıntılarını uydurma.
- **Kullanıcı kuralı:** Yalnızca başlıktan oluşan haber paylaşılmaz; açıklamada birkaç tam cümlelik haber metni olur. Haberde il geçiyorsa il adı yazılır. Olay yurt dışındaysa (haberde ülke ya da bilinen yabancı şehir/eyalet geçiyorsa, ör. Los Angeles → ABD) 📍 satırına ülke adı yazılır (kullanıcı 2026-12-19).

## 10. VİDEO SÜRESİ VE BÖLME

Her WhatsApp Durumu video bölümü en fazla 90 saniye olmalıdır.

90 saniyeyi aşan videolar kronolojik sırayla bölünmelidir.

Örnek, 3 dakika 20 saniyelik video:

- Birinci bölüm: 00:00–01:30.
- İkinci bölüm: 01:30–03:00.
- Üçüncü bölüm: 03:00–03:20.

Kurallar:

- Önemli kareleri veya sesleri atlama.
- Görüntünün kronolojik sırasını bozma.
- Ses devamlılığını koru.
- Mümkün olduğunca orijinal kaliteyi koru.
- WhatsApp veya WAHA sürümünün gerçek yükleme sınırı 90 saniyeden düşükse o sınıra uy.
- Aynı videonun parçalarını art arda yayımla.
- Aynı videonun parçaları arasında 4 saat 15 dakika bekleme.
- Son parça yayımlandıktan sonra normal yayın aralığını yeniden başlat.
- **Güncel uygulama:** En fazla 5 parça (7,5 dakika) bölünür. Daha uzun videolar yarım kalmasın diye hiç paylaşılmaz.
- **Parça yazıları (kullanıcı, 2026-12-14):** Yazının tamamı (kaynak ve bağlantı dahil) 1. videonun altına sığıyorsa hepsi 1. videonun altına yazılır, 2. videonun altına hiçbir şey yazılmaz. Yazı uzunsa ve 1. videonun altına sığmıyorsa, sığmayan kısım 2. videonun altına (gerekirse sonrakilere) yazılır. Aynı yazı iki videoya tekrar yazılmaz.
- **Sığmayan yazı (kullanıcı, 2026-12-17):** Video tek parçaysa ve yazı sığmıyorsa yazı kelimenin ortasında kesilmez ("Veysi Ç…" gibi); sığan son tam cümlede ya da "—" ile ayrılmış son tam maddede biter, ardından kaynak satırı gelir. gusholderhaber'in "Günün en önemli gelişmeleri / gündem özeti" toplu paylaşımları hiç paylaşılmaz (büyük İ harfi yüzünden bu filtre çalışmıyordu, düzeltildi).

## 11. ZAMANLAYICILAR

Bu sistemde kontrol ve yayın zamanlayıcıları birbirinden bağımsızdır.

### A. Haber kontrolü: 15 dakika

Her 15 dakikada bir:

1. Belirtilen X hesaplarını kontrol et (geriye dönük 24 saat).
2. Öncelikle komik videoları ara.
3. Şaşırtıcı ve viral videoları ara.
4. Polis, asayiş ve güvenlik içeriklerini kontrol et.
5. Deprem, afet ve kurtarma içeriklerini kontrol et.
6. Son dakika RSS kaynaklarını kontrol et (geriye dönük 2 saat).
7. Diğer RSS kaynaklarını kontrol et (geriye dönük 30 dakika).
8. Türkçe dil filtresini uygula.
9. Gerçeklik ve güvenilirlik kontrolü yap.
10. İçerikleri puanla.
11. Yinelenen haberleri ayıkla.
12. Uygun haberleri kalıcı yayın kuyruğuna ekle.

### B. Normal yayın: 4 saat 15 dakika

Normal koşullarda WhatsApp Durumu paylaşımı her **4 saat 15 dakikada** bir yapılmalıdır.

Kurallar:

- Kontrolün 15 dakikada bir yapılması, her kontrol sonrasında paylaşım yapılacağı anlamına gelmez.
- Yayın zamanı son başarılı **normal** paylaşım zamanından hesaplanmalıdır.
- Kuyruk boşsa hiçbir içerik uydurma.
- Eski haberleri tekrar paylaşma.
- Yeni içerik gelene kadar bekle.
- Kontroller 15 dakikada bir devam etsin.
- Birden fazla haber varsa sırayla seç: X'ten videolu haber, yoksa RSS'ten videolu haber, yoksa son dakika, yoksa diğer RSS. Öncelik her zaman videolu haberlerdedir.
- Puanı 60'ın altındaki haber normal sırada paylaşılmaz.
- Aynı grup içinde puanı ve güvenilirliği yüksek olanı seç.
- Başarısız gönderim başarılı olarak kaydedilmesin.
- Sistem yeniden başlatıldığında zamanlayıcı sıfırlanmasın.
- Normal paylaşım, herhangi bir paylaşımdan (anında paylaşımlar dahil) en az **2 saat 15 dakika** (135 dakika) sonra yapılır.

### C. Anında paylaşım istisnası

Aşağıdakiler 4 saat 15 dakikalık aralığı beklemeden anında paylaşılabilir:

1. **Komik, komik emojili, viral, sosyal medyada ilgi gören ve tepki çeken içerikler.**
2. **Çok önemli son dakika haberleri:** terör saldırısı, savaş, büyük afet, 5 ve üzeri can kaybı, 5 ve üzeri büyüklükte deprem. Haber en fazla 30 dakikalık, tek ve taze bir olay olmalıdır. Yurt dışındaki saldırı ve çatışmalar ancak 5 ve üzeri can kaybında bu gruba girer; Türkiye'yi ilgilendiren olaylarda (şehit, Türk ili) bu sınır aranmaz. Dava, duruşma, mahkeme, yıl dönümü, anma ve geçmiş olay haberleri; aylar içinde biriken toplam sayılar ("1 Nisan'dan bu yana 6 kişi"); soru ve analiz haberleri ("neden artıyor?") bu gruba girmez.

Anında paylaşılacak haberin önem puanı en az **75** olmalıdır. Birden fazla aday varsa önce videolu olan, sonra puanı yüksek olan seçilir.

Değişmez koruma kuralları (kullanıcı onaylı):

- **Kural 1:** Anında paylaşımlar arasında en az **2 saat 15 dakika** (135 dakika) olur.
- **Kural 2:** Anında paylaşımlar normal paylaşım **sayacını sıfırlamaz**; normal sıra kendi zamanında devam eder.

## 12. KALICI HABER KUYRUĞU VE MÜKERRER KONTROLÜ

Aşağıdaki bilgileri kalıcı olarak sakla:

- Olay kimliği.
- Haber başlığı.
- Haber URL'si.
- Kaynak adı.
- Kaynak türü.
- Yayın tarihi ve saati.
- Olay tarihi.
- Olay yeri.
- Kategori.
- Puan.
- Güven düzeyi.
- Video/görsel durumu.
- Doğrulama sonucu.
- Yayın durumu.
- WhatsApp paylaşım tarihi.
- Kullanılan sunucu.
- Gönderim sonucu.
- Paylaşımın anında mı, normal sırayla mı yapıldığı.

Aynı olay farklı başlıklarla yayımlansa bile tekrar olarak algıla.

Aynı haberin farklı kaynaklarda yayımlanmasını tek olay olarak değerlendir.

Önemli yeni gelişme varsa ayrı bir güncelleme haberi oluşturulabilir.

Daha önce yayımlanan haberleri maddi bir gelişme olmadıkça yeniden paylaşma.

Yayın kuyruğu, haber geçmişi ve zamanlayıcı bilgileri Docker veya sunucu yeniden başlatıldığında kaybolmamalıdır.

## 13. DÖRT KADEMELİ YEDEKLİ YAYIN ALTYAPISI

Sistemin yayın altyapısı tek bir bilgisayara bağlı kalmamalıdır. Dört ayrı yayın merkezi kullanılmalıdır.

Yayın önceliği:

1. Windows 11 bilgisayar + Docker + WAHA (GOWS).
2. TSArena.
3. Fly.io.
4. Render.

### Birinci kademe: yerel bilgisayar

Bilgisayar açık, Docker çalışıyor, WAHA bağlantısı sağlıklı ve WhatsApp oturumu aktifse bütün WhatsApp paylaşımlarını yerel bilgisayardaki WAHA gerçekleştirsin.

Yerel sistemin kontrolleri:

- Windows erişilebilir mi?
- Docker Desktop çalışıyor mu?
- WAHA konteyneri çalışıyor mu?
- GOWS motoru aktif mi?
- WhatsApp oturumu bağlı mı?
- API erişilebilir mi?
- Gerçek gönderim gerçekleştirilebiliyor mu?

Sadece Docker'ın açık olması yeterli değildir. Gerçek gönderim yeteneği doğrulanmalıdır.

### İkinci kademe: TSArena

> 2026-12-15: TSArena botu artık doğrudan TSArena sunucusunda çalışır (`/opt/waha-news`, Docker, 60 saniyelik döngü, `BOT_ROLE=oracle`; kod GitHub `core` dalından `haber-botu-guncelle` ile 30 dakikada bir güncellenir). GitHub'daki eski kopya yalnızca `NEWS_ORACLE_ON_GITHUB=true` değişkeniyle çalışır, çünkü TSArena'nın DDoS koruma katmanı yurt dışına giden büyük cevapları yavaşlatıyor. Sıra kuralı değişmedi.

Yerel bilgisayar kapalıysa, Docker çalışmıyorsa veya WAHA gönderim yapamıyorsa TSArena otomatik devreye girsin. TSArena'nın kendi servisleri, WAHA bağlantısı ve WhatsApp oturumu çalışır durumda olmalıdır.

### Üçüncü kademe: Fly.io

TSArena çalışmıyorsa veya WhatsApp paylaşımını gerçekleştiremiyorsa Fly.io devreye girsin.

### Dördüncü kademe: Render

Fly.io da başarısız olursa Render devreye girsin. Render da başarısız olursa:

- Hata kaydı oluştur.
- Yeniden deneme mekanizmasını çalıştır.
- Haber kuyruğunu koru.
- Kullanıcıyı bilgilendir.
- Başarısız gönderimi başarılı olarak kaydetme.

### Otomatik geçiş kuralları

- Dört platformun çalışma durumu düzenli olarak kontrol edilmelidir.
- Bir platformun çalışıyor görünmesi yeterli değildir; WhatsApp gönderim yeteneği de doğrulanmalıdır.
- Bir platform başarısız olduğunda sıradaki sağlıklı platforma geçilmelidir.
- Birinci platform tekrar sağlıklı hâle geldiğinde öncelik sırasına göre yeniden birinci platforma dönülmelidir.
- Geçiş sırasında haber kuyruğu, yayın geçmişi ve zamanlayıcılar korunmalıdır.
- Aynı anda yalnızca bir platform yayın yapmalıdır.
- Dağıtık kilit veya eşdeğer bir mekanizma kullanılmalıdır.
- Aynı haberin birden fazla platform tarafından eş zamanlı gönderilmesi engellenmelidir.
- Gönderim sonucu belirsizse başka platforma geçmeden önce gönderimin gerçekleşip gerçekleşmediği doğrulanmalıdır.
- Başarısız gönderimlerde güvenli yeniden deneme uygulanmalıdır.
- **Bütün ayarlar dört platforma birden uygulanır.**

### Ortak veri ve senkronizasyon

Dört platform aynı kalıcı veri yapısını kullanmalıdır. Ortak saklanacak bilgiler:

- Haber kaynakları.
- RSS kaynaklarının sağlık durumları.
- X kaynaklarının kontrol geçmişi.
- Haber kuyruğu.
- Doğrulama sonuçları.
- Haber puanları.
- Yayın geçmişi.
- Mükerrer kontrol kayıtları.
- Son kontrol zamanı.
- Son başarılı yayın zamanı.
- Sonraki normal yayın zamanı.
- Video bölme bilgileri.
- Hata kayıtları.
- Aktif yayıncı bilgisi.
- Acil yayın kayıtları.

Merkezi ve kalıcı bir veritabanı kullanılmalıdır.

Veritabanı erişilemezse sistem doğrulanmamış veya mükerrer paylaşım yapmamalı, güvenli şekilde beklemelidir.

## 14. SÜREKLİ GÜNCELLEME VE GÜNCELLEME SONRASI ÇALIŞMA

Bütün sistem bileşenleri düzenli olarak güncel tutulmalıdır.

Güncelleme kapsamı:

- Windows 11.
- Docker Desktop.
- Docker imajları.
- WAHA.
- GOWS.
- TSArena servisleri.
- Fly.io servisleri.
- Render servisleri.
- Uygulama kodları.
- Programlama dili ve paket bağımlılıkları.
- RSS okuyucuları.
- X entegrasyonları.
- API entegrasyonları.
- Veritabanı.
- Güvenlik bileşenleri.
- Zamanlayıcılar.
- Video işleme araçları.

### Güncelleme kuralları

1. Yeni kararlı sürümleri ve güvenlik güncellemelerini düzenli kontrol et.
2. Güncellemeden önce mevcut çalışan sürümleri kaydet.
3. Veritabanını yedekle.
4. Yapılandırma dosyalarını yedekle.
5. Haber kuyruğunu ve yayın geçmişini koru.
6. Sürüm uyumluluğunu kontrol et.
7. Güncellemenin diğer bileşenlere etkisini değerlendir.
8. Mümkünse önce test ortamında dene.
9. Başarılı testten sonra üretim ortamına uygula.
10. Gerekli servisleri kontrollü şekilde yeniden başlat.
11. Veritabanı şema değişikliklerini güvenli şekilde uygula.
12. Güncelleme sonrasında bütün servisleri tekrar kontrol et.

### Güncelleme sonrası zorunlu testler

Her güncellemeden sonra aşağıdaki testleri gerçekleştir:

- Uygulama açılıyor mu?
- Docker konteynerleri çalışıyor mu?
- WAHA bağlantısı sağlıklı mı?
- GOWS motoru çalışıyor mu?
- WhatsApp oturumu aktif mi?
- RSS kaynakları okunabiliyor mu?
- X kaynaklarına erişilebiliyor mu?
- Türkçe dil filtresi çalışıyor mu?
- Haber doğrulama mekanizması çalışıyor mu?
- Veritabanı erişilebilir mi?
- Haber kuyruğu korunmuş mu?
- Mükerrer kontrolü çalışıyor mu?
- 15 dakikalık kontrol zamanlayıcısı aktif mi?
- 4 saat 15 dakikalık yayın zamanlayıcısı aktif mi?
- TSArena, Fly.io ve Render yedekleri erişilebilir mi?
- Otomatik geçiş mekanizması çalışıyor mu?
- WhatsApp gönderimi gerçekleştirilebiliyor mu?

Güncelleme tamamlandıktan sonra sistemin sadece açılması yeterli değildir. Bütün temel işlevler doğrulanmış ve çalışır durumda olmalıdır.

### Geri alma mekanizması

Güncelleme sonrasında kritik hata oluşursa:

- Son çalışan kararlı sürüme dön.
- Veritabanı ve yapılandırma tutarlılığını koru.
- Gerekirse önceki Docker imajını kullan.
- Hatalı platformu geçici olarak devre dışı bırak.
- Diğer sağlıklı platformdan yayına devam et.
- Hata ve geri alma işlemini kaydet.

Güncelleme nedeniyle hiçbir haber, kuyruk kaydı veya zamanlama bilgisi kaybolmamalıdır.

Bir platform güncellenirken diğer çalışan platformlar hizmet vermeye devam edebilmelidir.

Güncelleme işlemleri güvenlik ve kararlılık açısından doğrulanmamış sürümlere körü körüne geçiş yapmamalıdır.

## 15. SİSTEM GÜVENLİĞİ VE OPERASYONEL KURALLAR

- API anahtarlarını kod içerisine açık şekilde yazma.
- Parolaları ve oturum bilgilerini güvenli ortam değişkenlerinde sakla.
- Yönetim panellerini gereksiz yere internete açma.
- Servislerin erişim izinlerini sınırla.
- Yedekleri güvenli şekilde sakla.
- Loglarda gizli anahtarları gösterme.
- Yetkisiz erişimi engelle.
- WhatsApp oturum bilgilerini koru.
- Platformların kullanım koşullarına ve API kısıtlamalarına uy.
- Gerçekten erişilemeyen bir servisi çalışıyor gibi gösterme.

X erişimi, video indirme, medya yükleme, WhatsApp paylaşımı ve bulut servislerinin kullanılabilirliği ilgili API, izin ve hizmet koşullarına bağlıdır. Bu yetenekleri gerçek ortamda test etmeden çalışıyor kabul etme.

## 16. GÜNLÜK HABER BÜLTENİ

WhatsApp yayın kuyruğundan ayrı bir günlük haber özeti hazırla. Özellikle şu konulara ağırlık ver:

1. Savunma sanayisi ve askerî teknoloji.
2. Uzay ve bilim.
3. Ekonomi ve finans.
4. Otomobiller ve yeni teknolojiler.
5. Yapay zekâ ve yeni model gelişmeleri.

Günlük özette:

- Önemli gelişmeleri seç.
- Türkçe kaynak kullan.
- Kaynak bağlantılarını ekle.
- Haberleri kısa ama bilgilendirici şekilde özetle.
- Önem derecesine göre sırala.
- Doğrulanmamış iddiaları kesin bilgi olarak sunma.
- Haber bulunmayan kategoriler için içerik uydurma.

Bu günlük bülten WhatsApp yayın kuyruğundan bağımsız tutulmalıdır.

## 17. SİSTEM DURUM RAPORU

Sistem düzenli olarak aşağıdaki bilgileri raporlamalıdır.

### X kaynakları

- Kontrol edilen hesap sayısı.
- Erişilebilen hesap sayısı.
- Erişilemeyen hesaplar.
- Bulunan komik videolar.
- Bulunan viral videolar.
- Bulunan diğer önemli videolar.

### RSS kaynakları

- Kontrol edilen kaynak sayısı.
- Çalışan kaynaklar.
- Boş kaynaklar.
- Geçersiz kaynaklar.
- Erişilemeyen kaynaklar.
- Güncel olmayan kaynaklar.
- Türkçe olmayan içerikler.
- Geçici hata veren kaynaklar.

### İçerik durumu

- Bulunan haber sayısı.
- Doğrulanan haber sayısı.
- Reddedilen haber sayısı.
- Yapay zekâ veya manipülasyon şüphesi nedeniyle reddedilen video sayısı.
- Mükerrer içerik sayısı.
- Yayına hazır içerik sayısı.
- Kuyruktaki içerik sayısı.

### Yayın durumu

- Yayımlanan WhatsApp durumları.
- Bölünmüş videolar.
- Video parça sayıları.
- Başarısız gönderimler.
- Son başarılı yayın zamanı.
- Sonraki normal yayın zamanı.
- Son anında/acil yayın bilgisi.

### Sunucu durumu

- Windows 11: Açık / Kapalı / Erişilemiyor.
- Docker: Çalışıyor / Çalışmıyor.
- WAHA GOWS: Bağlı / Bağlantı Yok.
- TSArena: Sağlıklı / Hatalı.
- Fly.io: Sağlıklı / Hatalı.
- Render: Sağlıklı / Hatalı.
- Aktif yayıncı platform.
- Yedek yayıncıların durumu.
- Son sağlık kontrolü zamanı.

### Güncelleme durumu

- Son güncelleme tarihi.
- Kullanılan sürümler.
- Bekleyen kararlı güncellemeler.
- Başarısız güncellemeler.
- Son güncelleme sonrası test sonucu.
- Geri alma işlemi olup olmadığı.

## 18. TEKNİK MİMARİ VE UYGULAMA

Sistemi aşağıdaki bileşenlere ayır:

1. X kaynak takip modülü.
2. RSS kaynak takip modülü.
3. Türkçe dil kontrol modülü.
4. Haber sınıflandırma modülü.
5. Video ve görsel inceleme modülü.
6. Yapay zekâ ve manipülasyon kontrol modülü.
7. Haber doğrulama modülü.
8. Haber puanlama modülü.
9. Mükerrer içerik kontrol modülü.
10. Kalıcı haber kuyruğu.
11. Video süre ölçme ve bölme modülü.
12. WhatsApp WAHA entegrasyonu.
13. Sunucu sağlık kontrol modülü.
14. Otomatik sunucu geçiş modülü.
15. Kalıcı veritabanı ve senkronizasyon modülü.
16. 15 dakikalık kontrol zamanlayıcısı.
17. 4 saat 15 dakikalık yayın zamanlayıcısı.
18. Güncelleme ve geri alma modülü.
19. Hata kayıt ve yeniden deneme modülü.
20. Sistem durum raporu modülü.

Mimaride modüller birbirinden bağımsız çalışabilecek şekilde tasarlanmalıdır.

Bir RSS kaynağı başarısız olduğunda diğer kaynaklar çalışmaya devam etmelidir.

Bir sunucu başarısız olduğunda diğer sunucular yayın görevini devralabilmelidir.

Bir güncelleme başarısız olduğunda bütün sistemin durması engellenmelidir.

Yayın kuyruğu, kontrol zamanlayıcısı ve yayın zamanlayıcısı birbirinden bağımsız olmalıdır.

## 19. KURULUM VE UYGULAMA YÖNTEMİ

Sistemi yalnızca bir prompt veya teorik mimari olarak bırakma. Gerçekten çalıştırılabilir bir uygulama oluştur.

Kurulum sürecinde:

- Önce mevcut Windows 11, Docker ve WAHA kurulumunu incele.
- Var olan çalışan yapılandırmaları gereksiz yere bozma.
- Mevcut verileri ve ayarları yedekle.
- Eksik bileşenleri tespit et.
- Her bileşeni sırayla kur ve test et.
- TSArena, Fly.io ve Render hesapları ile gerekli erişimlerin mevcut olup olmadığını kontrol et.
- Eksik API anahtarı, oturum veya bağlantı bilgilerini kullanıcıdan iste.
- Kullanıcıdan gerekli izinleri almadan dış sistemlerde işlem yapma.
- Her aşamada gerçek test sonucu göster.
- Yapılmamış işlemleri tamamlanmış gibi raporlama.
- Üretim ortamına geçmeden önce uçtan uca test yap.
- Docker yeniden başlatma ve bilgisayar kapanıp açılma senaryolarını dene.
- Yedek sunucu geçişini test et.
- Güncelleme ve geri alma mekanizmasını test et.
- WhatsApp'a gönderim yapıldığını gerçek sonuçla doğrula.

Önce yerel Windows + Docker + WAHA sistemini çalışır hâle getir. Ardından TSArena, Fly.io ve Render yedeklerini sırayla yapılandır.

Bütün sistemler hazır olmadan kesintisiz çalışma garantisi verme.

## 20. DEĞİŞMEZ SİSTEM KURALLARI

1. İlk öncelik gerçek ve komik X videolarıdır.
2. İkinci öncelik şaşırtıcı, ilginç ve viral videolardır.
3. Üçüncü öncelik polis, asayiş ve güvenlik videolarıdır.
4. Dördüncü öncelik deprem, afet ve kurtarma içerikleridir.
5. Sonra diğer önemli X videoları gelir.
6. Ardından son dakika RSS haberleri gelir.
7. Son olarak diğer RSS kategorileri değerlendirilir.
8. Yalnızca Türkçe kaynak ve Türkçe haber kullanılır.
9. Her video gerçeklik kontrolünden geçirilir.
10. Yapay zekâ ile üretilmiş sahte videolar gerçekmiş gibi yayımlanmaz.
11. Her haber ayrı WhatsApp Durumu olarak yayımlanır.
12. Her video bölümü en fazla 90 saniye olur; gerçek WhatsApp sınırı daha düşükse ona uyulur.
13. Aynı videonun bölümleri art arda yayımlanır.
14. Haber kaynakları her 15 dakikada bir kontrol edilir.
15. Normal WhatsApp paylaşımı **4 saat 15 dakikada** bir yapılır; sayaç son normal paylaşımdan hesaplanır.
16. Komik, komik emojili, viral, ilgi gören ve tepki çeken içerikler ile çok önemli son dakika haberleri anında paylaşılabilir.
17. Anında paylaşımlar arasında en az 2 saat 15 dakika olur.
18. Anında paylaşımlar normal paylaşım sayacını sıfırlamaz.
19. Kuyruk boşsa içerik uydurulmaz.
20. Aynı haber ikinci kez yayımlanmaz.
21. Siyasi haberler de diğer haberler gibi paylaşılabilir.
22. Windows + Docker + WAHA birinci yayın merkezidir.
23. TSArena ikinci yayın merkezidir.
24. Fly.io üçüncü yayın merkezidir.
25. Render dördüncü yayın merkezidir.
26. Yayıncı sistemler arasında otomatik geçiş yapılır.
27. Aynı anda yalnızca bir yayıncı aktif olur.
28. Yayın geçmişi ve zamanlayıcılar kalıcı olarak saklanır.
29. Güncellemeler düzenli kontrol edilir; güncelleme sonrasında bütün servisler test edilir.
30. Güncelleme sonrası sistem çalışır durumda değilse geri alma veya yedek sisteme geçiş uygulanır.
31. Hiçbir platform test edilmeden sağlıklı kabul edilmez.
32. Hiçbir haber, kaynak, görsel, video veya olay bilgisi uydurulmaz.
33. Öncelik her zaman videolu haberlerdedir.
34. Anında paylaşım için önem puanı en az 75, normal paylaşım için en az 60 olmalıdır.

## SİSTEMİN NİHAİ HEDEFİ

Türkiye merkezli, Türkçe kaynaklarla çalışan, önce gerçek komik ve viral X videolarını bulan, ardından önemli gelişmeleri takip eden, haberleri doğrulayan, içerikleri otomatik sıralayan ve WhatsApp Durumu üzerinden paylaşan profesyonel bir haber merkezi kur.

Bu haber merkezi:

- 15 dakikada bir kaynakları kontrol etmeli.
- Normal şartlarda 4 saat 15 dakikada bir paylaşım yapmalı.
- Komik, viral, ilgi gören ve tepki çeken içerikleri ve çok önemli son dakika haberlerini bekletmemeli (aralarında en az 2 saat 15 dakika).
- Video içeriklerini 90 saniyeyi aşmayacak şekilde bölmeli.
- Mükerrer paylaşımı engellemeli.
- Bilgisayar açıkken yerel Docker + WAHA sistemini kullanmalı.
- Bilgisayar kapalı veya WAHA başarısız olduğunda sırasıyla TSArena, Fly.io ve Render'a geçmeli.
- Bütün sistemlerini düzenli güncellemeli.
- Güncelleme sonrasında testlerini tamamlayıp çalışmaya devam etmeli.
- Hata durumunda yedek sistemden devam etmeli.
- Haber kuyruğunu ve yayın geçmişini kaybetmemeli.
- Hiçbir zaman doğrulanmamış veya uydurma içerik yayımlamamalı.

**ANA FELSEFE:** Önce güldüren gerçek videolar. Sonra şaşırtan ve viral görüntüler. Ardından asayiş, güvenlik, afet ve kurtarma. Sonra son dakika haberleri ve diğer önemli gelişmeler. 15 dakikada bir kontrol. Normal şartlarda 4 saat 15 dakikada bir yayın; komik, viral ve çok önemli olanlar anında. Dört kademeli yedek yayın sistemi. Sürekli güncel ve test edilmiş altyapı. Sıfır uydurma haber.

---

## EK: KODDA HENÜZ UYGULANMAYAN MADDELER (8 Aralık 2026)

Bu yazıda olup botta henüz bulunmayanlar (yapılınca buradan silinir):

- Videolar için yapay zekâ / deepfake / manipülasyon kontrolü (Bölüm 7). Şu an yalnızca kaynak, tarih ve mükerrer kontrolü var.
- Günlük haber bülteni (Bölüm 16).
- Sistem durum raporu (Bölüm 17).
- RSS kaynak sağlık durumlarının kalıcı kaydı ve otomatik devre dışı bırakma (Bölüm 5). Şu an hatalı kaynak o taramada atlanıyor.
- Dört platform için tek merkezi veritabanı (Bölüm 13). Şu an mükerrer kontrolü WhatsApp Durum geçmişi ve her botun kendi kaydıyla yapılıyor; koordinasyon TSArena'daki koordinatörle sağlanıyor.
- Otomatik bileşen güncellemesi ve güncelleme sonrası testler (Bölüm 14). Şu an PC'de günlük Docker/WAHA güncelleme görevi var.

## ÖZEL GÜN KUTLAMALARI (kullanıcı isteği, 10.12.2026; güncelleme 13.12.2026)
**Beklemeden paylaşılır (13.12.2026):** Bayram, kandil, cuma ve diğer dini günler ile Öğretmenler Günü, Anneler Günü, 10 Kasım Atatürk'ü Anma, Türkçülük Günü, Polis Haftası gibi günlerin mesajları hiçbir haber zamanlayıcısına bakılmadan gün başlar başlamaz paylaşılır; aynı güne denk gelen birden fazla mesaj (ör. cuma + kandil) aynı anda paylaşılır, sıra beklemez. Bayramlarda **yalnızca bayramın ilk günü** paylaşılır.
Haberlerden ayrı olarak, özel günlerde gün başlar başlamaz (zamanlayıcı yok; kullanıcı 10.12.2026) o gün **bir kez** kutlama durumu paylaşılır (hangi bot devredeyse o paylaşır; koordinatör aynı kutlamanın ikinci kez paylaşılmasını engeller). Önce internetten o güne ait, üzerinde söz yazan bir görsel aranır (Türk haber sitelerinin o günün resimli mesaj yazılarının görselleri, Bing Haber RSS üzerinden; sonra Bing görsel arama; görselin adresinde, sayfasında ya da başlığında o günün adı geçmelidir); bulunamazsa kart yerelde çizilir (yapay zekâ resmi değildir). Açıklamanın ilk satırı kısa kutlamadır (kandilde "Kandiliniz kutlu olsun 🌙", bayramda "Bayramınız kutlu olsun"), altında birkaç tam cümle olur; engel listesindekiler göremez. Haber zamanlayıcılarını etkilemez.
- Dini günler (Diyanet'in resmi listesine göre; kandil, gecesinin başladığı gün paylaşılır): Regaip, Miraç, Berat, Kadir Gecesi, Mevlid Kandili, Üç Ayların başlangıcı, Ramazan başlangıcı, Ramazan Bayramı 1. gün, Kurban Bayramı 1. gün, Hicri yılbaşı. Tarihler `RELIGIOUS_DAYS` içinde 2028 sonuna kadar var; her yıl Diyanet'in yeni listesinden eklenmeli.
- Her cuma: "Hayırlı Cumalar 🕌" (internetten dini bir cuma görseli; kullanıcı 10.12.2026).
- Milli bayramlar ve anma günleri: 12 Mart İstiklal Marşı'nın Kabulü ve Mehmet Akif Ersoy'u Anma (anma diliyle), 23 Nisan, 3 Mayıs Türkçülük Günü, 19 Mayıs, 30 Ağustos, 29 Ekim (kutlama); 18 Mart, 15 Temmuz, 10 Kasım (anma diliyle).
- Özel günler: Yılbaşı, 8 Mart Kadınlar Günü, 14 Mart Tıp Bayramı, 10 Nisan Polis Haftası, 1 Mayıs, Anneler Günü (Mayıs'ın 2. pazarı), Babalar Günü (Haziran'ın 3. pazarı), 14 Haziran Jandarma, 19 Eylül Gaziler Günü, 24 Kasım Öğretmenler Günü.
- Kapatmak için `SPECIAL_DAYS_ENABLED=false`; saat `SPECIAL_DAY_HOUR` ile değişir.

## ŞEHİT HABERLERİ (kullanıcı isteği, 10.12.2026; güncelleme 13.12.2026)
**14.12.2026 kullanıcı isteği: bu öncelik KALDIRILDI** (çok sık paylaşım oldu). Şehit ve patlama haberleri yeniden normal sırada bekler; çok önemli son dakika kuralına (terör, 5+ can kaybı vb.) uyanlar o kuralla gider. Açmak için `MARTYR_IMMEDIATE=true` / `EXPLOSION_IMMEDIATE=true`.

(Eski kural) Askerimizin, polisimizin, jandarmamızın şehit olduğu taze haberler **hiçbir zamanlayıcıya bakılmadan anında** paylaşılır, bekleme listesine girmez. Yalnızca **Türk askeri ve polisi** (TSK, Mehmetçik, jandarma, emniyet, bekçi, korucu) sayılır; Gazze, Filistin, Lübnan gibi yabancı ülkelerdeki "şehit" haberleri bu kurala girmez. Açıklamanın başına "🇹🇷 Şehitlerimize Allah'tan rahmet, ailelerine ve milletimize başsağlığı diliyoruz." yazılır. Yıl dönümü, anma töreni, mezar ziyareti gibi eski olay haberleri bu kurala girmez. Kapatmak için `MARTYR_IMMEDIATE=false`.

## PATLAMA HABERLERİ (kullanıcı isteği, 13.12.2026)
**14.12.2026 kullanıcı isteği: bu öncelik KALDIRILDI** (çok sık paylaşım oldu). Şehit ve patlama haberleri yeniden normal sırada bekler; çok önemli son dakika kuralına (terör, 5+ can kaybı vb.) uyanlar o kuralla gider. Açmak için `MARTYR_IMMEDIATE=true` / `EXPLOSION_IMMEDIATE=true`.

(Eski kural) Taze patlama haberleri (patlama, bombalı saldırı, doğalgaz/tüp patlaması, infilak) **hiçbir zamanlayıcıya bakılmadan anında** paylaşılır, bekleme listesine girmez. Türkçe kaynaklardaki her gerçek patlama haberi sayılır. "Fiyatlarda patlama", "satış patlaması" gibi mecaz kullanımlar ile dava, anma, yıl dönümü haberleri sayılmaz. Şehit ve patlama haberleri 2 saate kadar taze sayılır. Kapatmak için `EXPLOSION_IMMEDIATE=false`.

## SALDIRI HABERLERİ (kullanıcı isteği, 13.12.2026)
Taze saldırı haberleri (silahlı, bıçaklı, pompalı tüfekli saldırı, terör saldırısı, rehine olayı, linç, darp) **hiçbir zamanlayıcıya bakılmadan anında** paylaşılır, bekleme listesine girmez. **Okullardaki saldırılar** (okul, lise, ortaokul, üniversite, öğrenci, öğretmen) en öne alınır; sıralama: şehit haberi > okul saldırısı > diğer saldırı ve patlama haberleri. Siber saldırı, sözlü saldırı, spor (hücum, atak), dava, karar, anma ve yıl dönümü haberleri sayılmaz. Saldırı haberleri 2 saate kadar taze sayılır. Kapatmak için `ATTACK_IMMEDIATE=false`.


## ANINDA PAYLAŞIM (kullanıcı isteği, 14.12.2026)
Şehit, patlama, saldırı ve çok önemli son dakika haberleri artık anında paylaşılmaz; hepsi normal zamanlayıcılarla sırasını bekler. Yalnızca **özel gün kutlamaları** (bayram, kandil, milli günler) anında paylaşılır. Açmak için `MARTYR_IMMEDIATE` / `EXPLOSION_IMMEDIATE` / `ATTACK_IMMEDIATE` / `EMERGENCY_IMMEDIATE` = `true`.

## AYNI SUÇ HABERİNİN TEKRARI (kullanıcı isteği, 14 Aralık 2026)

Aynı suç/saldırı olayı başka bir siteden farklı kelimelerle gelirse son 24 saatte paylaşılmışsa tekrar paylaşılmaz. Kontrol yalnız suç ve saldırı başlıklarında yapılır: kelimelerin ilk 4 harfi karşılaştırılır, genel kelimeler (İsrail, Gazze, saldırı, şehit, büyük şehir adları gibi) sayılmaz, ortak bir yer veya kişi adı (ör. Kağıthane) güçlü kanıt sayılır. Örnek: "Borcunu isteyen kişi silahla vuruldu" ile "Borcunu istedi, silahla vuruldu!" aynı haberdir.

## KOMİK / GÜLEN EMOJİLİ HABERLER EN ÖNCELİKLİ (kullanıcı, 2026-12-16)
Anlık paylaşım sırası: 1) başlığında/metninde gülen emoji (😂🤣😁😅😆😄 vb.) ya da komik kelime (komik, güldüren, kahkaha, mizah…) olan haberler, 2) viral / sosyal medyada ilgi gördü / tepki çekti haberleri. Komik varsa viral beklemeye kalır. İki anlık paylaşım (komik veya viral) arası 3 saat 15 dk (FUNNY_MIN_INTERVAL_MINUTES=195, PRIORITY_MIN_INTERVAL_MINUTES=195). Komik haberler diğer zamanlayıcılara takılmaz; önem puanı en az 60 (FUNNY_MIN_SCORE); video olanlar önce. Anlık paylaşımlar diğer zamanlayıcıları sıfırlamaz. Kapatmak: FUNNY_IMMEDIATE=false.


## Silahlı saldırı haberleri (2026-12-19)

Kullanıcı: "Silahlı saldırı haberlerini hemen paylaş, bu tarz olanları." Silahlı saldırı, kurşunlama, ateş açma, vurulma haberleri hiçbir sayacı beklemeden hemen paylaşılır (videolu olan önce). İki saldırı paylaşımı arasında en az 30 dakika olur (`ATTACK_MIN_INTERVAL_MINUTES`). Bu paylaşımlar normal sayaçları sıfırlamaz.

## Silahlı vurma VİDEOSU ve öncelik sırası (2026-12-20)

Kullanıcı: "Silahlı vurma videosu varsa sadece onu aniden paylaş; videosuz silahlı haberleri normal saati gelince paylaş." Artık yalnız **videosu olan** silahlı saldırı/vurulma haberleri sayaç beklemeden hemen paylaşılır (aralarında en az 30 dk). Videosuz silahlı haberler normal sıralarını bekler.

Kullanıcı: "Önceliğimiz videolu haberler, komikler, viral olanlar; ama en öncelik komikler." Anlık ve normal sıralamada her haber şu sırayla dizilir: **1) komik, 2) viral, 3) videolu, 4) resimli**; aynı seviyede olanlar önem puanına göre. Komik bir haber ile silahlı video aynı anda varsa önce komik haber gider, silahlı video bir sonraki turda gider. (Kod: `oncelik_sirasi()`, `saldiri_now` yalnız `video_url` olanlar.)

## Şehit haberleri ve şehit anma günleri (2026-12-22)

Kullanıcı: "Şehitlerimizle alakalı haberleri aniden paylaş, geçmişte de olabilir, günü gelince paylaş." Bu bölüm 14.12.2026 tarihli şehit kuralının yerine geçer.

- **Yeni şehit haberi:** Hiçbir haberi ve sayacı beklemeden hemen paylaşılır; yalnızca iki şehit haberi arasında en az 3 saat 15 dakika olur (`MARTYR_MIN_INTERVAL_MINUTES=195`). Yalnızca Türk askeri ve polisi (anma günlerinde ayrıca öğretmen ve savcı şehitlerimiz var). Cenaze, anma, dava ve tarihi olay haberleri sayılmaz. Kapatmak için `MARTYR_IMMEDIATE=false`.
- **Anma günleri (günü başlayınca, beklemeden):** 5 Ocak Fethi Sekin, 27 Şubat İdlib, 31 Mart Savcı Mehmet Selim Kiraz, 24 Mayıs Bingöl, 9 Haziran Öğretmen Aybüke Yalçın, 20 Temmuz Kıbrıs, 11 Ağustos Eren Bülbül ve Ferhat Gedik, 3 Ekim Aktütün, 21 Ekim Dağlıca, 11 Kasım C-130, 10 Aralık Beşiktaş, 17 Aralık Kayseri, 22 Aralık Sarıkamış; ayrıca 12.01 12 Ocak 2024 Pençe-Kilit, 14.02 Gara Şehitlerimiz, 17.02 17 Şubat 2016 Ankara, 4.03 4 Mart 2021 Bitlis, 4.04 4 Nisan 1953 Dumlupınar, 31.05 31 Mayıs 2017 Şırnak, 6.07 6 Temmuz 2025 Pençe-Kilit, 14.07 14 Temmuz 2011 Silvan, 26.08 26 Ağustos 2016 Cizre, 5.09 5 Eylül 2012 Afyonkarahisar, 6.09 6 Eylül 2015 Dağlıca, 8.09 8 Eylül 2015 Iğdır, 19.10 19 Ekim 2011 Çukurca. (18 Mart ve 15 Temmuz zaten vardı.)
- Bu günlerde internetten görsel alınmaz (siyasetçi fotoğrafı çıkıyordu). Kartta `/state/ozel-gun/<gün>.jpg` varsa o, yoksa botun kendi kartı kullanılır; resimler elle seçilmiştir (siyasetçi yok). Sarıkamış resmi kullanıcıdan.
- **Siyasiler konmaz (kullanıcı, 2026-12-22):** Milli günler ve anma günlerinde internetten görsel alınmaz; kandil, cuma ve diğer günlerde siyasetçi/yönetici geçen sonuçlar elenir.

## Deprem ve çöken bina haberleri (2026-12-22)

Kullanıcı: "Deprem ya da çöken binalar oluyor, misal Konya'da; bu haberi de aniden paylaş, paylaşımları arası da 3 saat 15 dk olsun."

- **Çöken bina:** Türkiye'de yeni bir bina, apartman, inşaat vb. çöktüğünde haber sırasını beklemeden hemen paylaşılır. Aynı ildeki aynı çökme 7 gün içinde bir kez paylaşılır. Neden çöktü, gözaltı, dava, ilan, uzman yorumu gibi haberler hemen paylaşılmaz. Kapatmak için `COLLAPSE_IMMEDIATE=false`.
- **Deprem:** 5 ve üzeri (`DEPREM_HEMEN_MIN_MAG`) hemen paylaşılır.
- **Ara:** Deprem ve çökme paylaşımları birbirinden en az 3 saat 15 dakika sonra gider (`DEPREM_MIN_INTERVAL_MINUTES=195`); komik, viral gibi diğer anlık paylaşımları beklemez.
- Derinlik (km), uzaklık, saat ve tarih deprem büyüklüğü sayılmaz (22 Aralık'ta Bursa haberinde 6,29 sayısı büyüklük sanılmıştı).
