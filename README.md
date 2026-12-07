# myk-mcp

[![test](https://github.com/alidoganerr/myk-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/alidoganerr/myk-mcp/actions/workflows/test.yml) [![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Mesleki Yeterlilik Kurumu'nun (MYK) ulusal meslek standartlarını ve ulusal yeterliliklerini Claude gibi MCP destekleyen bir asistanın içinden aramak ve okumak için küçük bir sunucu.

Resmi değildir, MYK ile bağı yoktur. Repoda MYK verisi yok; sunucu verileri portal.myk.gov.tr'den alıyor. Bağlayıcı metin, MYK'nın yayımladığı PDF'tir.

## Ne sorulabilir

- "Yazılım geliştirici için seviye 5 meslek standardı var mı, hangi görevleri sayıyor?"
- "Aşçı seviye 4 belgesini hangi kuruluşlar veriyor, ücretleri ne kadar?"
- "Kaynakçı çalıştırmak için MYK belgesi zorunlu mu?"
- "MYK'nın yeşil beceri saydığı seviye 3 yeterlilikler hangileri?"
- "Bu yeterliliğin teorik sınavında kaç soru var, süre ne kadar?"
- "İnşaat sektöründe seviye 3 standartları listele."
- "Son üç ayda hangi meslek standartları yayımlandı, hangi yeterlilikler güncelleniyor?"
- "Kalite kontrolcü standardından hangi yeterlilik çıkıyor?"

## Araçlar

| Araç | Ne yapar |
|---|---|
| `search_standards` | Meslek standartlarında ad, kod ya da sektöre göre arar; seviye ve sektörle süzülebilir. Resmi Gazete tarihi ve PDF linki döner. |
| `search_qualifications` | Yeterliliklerde arar. Belgenin zorunlu olup olmadığını, tehlikeli iş sayılıp sayılmadığını, revizyonları, onay tarihlerini, yetkili belgelendirme kuruluşlarını, telefonlarını, belge ücretlerini ve yetkisi askıda olanları döner. Belgesi zorunlu olanlar, tehlikeli işler ve MYK'nın dijital ya da yeşil beceri olarak işaretledikleri ayrıca süzülebilir. |
| `recent_changes` | Son 90 günde (ya da verilen sürede) Resmi Gazete'de yayımlanan standartları, onaylanan ya da revize edilen yeterlilikleri ve revizyonu süren yeterlilikleri, hangi onay aşamasında olduklarıyla birlikte listeler. |
| `related` | Standart ile yeterlilik arasında geçiş. Yeterlilik kodu verilirse PDF'inde kaynak gösterilen standartları getirir. Standart kodu verilirse adı benzeyen yeterliliklerin PDF'lerine tek tek bakar ve o standardı kaynak gösterenleri listeler; bu yön birkaç PDF indirdiği için daha yavaştır. |
| `search_document` | Bir standardın ya da yeterliliğin PDF'inde kelime arar, geçtiği yerleri çevresiyle getirir. Bütün metni okumadan "sınav", "iş sağlığı" gibi bir konuyu bulmak için. |
| `read_standard` | Bir standardın PDF metnini getirir, örneğin `13UMS0343-5`. |
| `read_qualification` | Bir yeterliliğin PDF metnini getirir; revizyon verilmezse en sonuncusunu. |

Aramada Türkçe karakter şart değil: "asci" ile "aşçı" aynı sonucu verir. Uzun PDF metinleri parça parça gelir, devamı `offset` ile istenir.

## Belge zorunluluğu

Portal, hangi yeterliliklerde belgenin zorunlu olduğunu ayrıca listeliyor; sunucu her yeterliliğe bu bilgiyi ekliyor. Çoğu, 5544 sayılı Kanun'un ek 1. maddesinden geliyor: Bakanlık tebliğinde sayılan tehlikeli ve çok tehlikeli mesleklerde MYK belgesi olmayan kişi çalıştırılamıyor. Ustalık belgesi olanlar ve ilgili alanda mesleki ve teknik eğitim diploması olanlar bu şarttan muaf. Birkaç yeterlilikte zorunluluk başka bir mevzuattan geliyor.

"Tehlikeli" işareti tek başına zorunluluk demek değil. Örneğin aşçılık tehlikeli iş sayılıyor ama belge zorunlu değil.

Dijital ve yeşil işaretleri de portalın kendi filtrelerinden geliyor; sunucu bir sınıflandırma yapmıyor. Dijitalde yazılım, blok zinciri, robot programlama gibi yeterlilikler, yeşilde atık ayırma, geri kazanım, atıksu arıtma gibi yeterlilikler var.

## Kurulum

[uv](https://docs.astral.sh/uv/) kuruluysa ayrıca bir şey indirmek gerekmiyor.

Claude Code:

```
claude mcp add myk -- uvx --from git+https://github.com/alidoganerr/myk-mcp myk-mcp
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "myk": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/alidoganerr/myk-mcp", "myk-mcp"]
    }
  }
}
```

uv yoksa pipx ile kurup komutun tam yolunu verin:

```
pipx install git+https://github.com/alidoganerr/myk-mcp
claude mcp add myk -- ~/.local/bin/myk-mcp
```

Tek dosyayı indirip `python3 myk_mcp.py` ile de çalışır (Python 3.9+). Bu durumda PDF okumak için `pip install pypdf` ya da poppler'ın `pdftotext` aracı gerekir; ikisi de yoksa arama çalışır, okuma araçları PDF linkini verir.

## Nasıl çalışıyor

Standart ve yeterlilik listeleri portalda birer sayfa; zorunluluk, tehlikeli iş ve onay aşaması listeleri de ayrı sayfalar. Sunucu bunları günde en fazla bir kez indirip `~/.cache/myk-mcp` altında tutuyor (`MYK_MCP_CACHE` ile değiştirilebilir). PDF'ler istek gelince indiriliyor ve yalnız sunucu açıkken bellekte duruyor, kalıcı olarak diske yazılmıyor. İki istek arasında en az bir saniye bekleniyor. Bu yüzden günün ilk çağrısı, portalın hızına göre bir dakika kadar sürebilir; sonrakiler önbellekten geliyor.

Portal sayfalarının yapısı değişirse ayrıştırma bozulur. Testler `tests/` altındaki uydurma örnek HTML'lerle çalışıyor; repoda MYK verisi yok. `python3 myk_mcp.py --check` portalı bir kez okuyup kaç standart ve yeterlilik bulduğunu yazar; GitHub'da haftada bir çalışıyor.

```
python3 -m unittest discover -s tests
```

## Haklar

Meslek standartları Resmi Gazete'de yayımlanıyor, yeterlilikler MYK Yönetim Kurulu kararıyla onaylanıyor. Metinlerin hakları MYK'ya ait; sunucu onları yalnız kullanıcının isteği üzerine portaldan getiriyor ve her sonuçta kaynağı gösteriyor.

Kod MIT lisanslı.

## In English

An MCP server for searching and reading Turkey's national occupational standards and qualifications published by MYK (Vocational Qualifications Authority). Unofficial; it fetches from portal.myk.gov.tr on request, keeps the lists in a local cache for a day, and the repo itself contains no MYK data. It can also list recently published standards and qualifications that are under revision. The documents are in Turkish.
