# myk-mcp

Mesleki Yeterlilik Kurumu'nun (MYK) ulusal meslek standartlarını ve ulusal yeterliliklerini, MCP destekleyen bir asistanın (Claude gibi) içinden aramak ve okumak için küçük bir sunucu.

Resmi değildir, MYK ile bağı yoktur. Bu repo veri tutmaz; sunucu her istekte portal.myk.gov.tr'den çeker. Bağlayıcı metin, MYK'nın yayımladığı PDF'tir.

## Araçlar

| Araç | Ne yapar |
|---|---|
| `search_standards` | Meslek standartlarında ad, kod ya da sektöre göre arar; seviye ve sektörle süzülebilir. Resmi Gazete tarihi ve PDF linki döner. |
| `search_qualifications` | Yeterliliklerde arar. Revizyonları, onay tarihlerini ve yetkili belgelendirme kuruluşlarını döner. |
| `read_standard` | Bir standardın PDF metnini getirir, örneğin `13UMS0343-5`. |
| `read_qualification` | Bir yeterliliğin PDF metnini getirir; revizyon verilmezse en sonuncusunu. |

Aramada Türkçe karakter şart değil: "asci" ile "aşçı" aynı sonucu verir. Uzun PDF metinleri parça parça gelir, devamı `offset` ile istenir.

Örnek soru: "Yazılım geliştirici için seviye 5 meslek standardı var mı, hangi görevleri sayıyor?"

## Kurulum

Python 3.9 ya da üstü yeterli, başka paket gerekmiyor. PDF'ten metin almak için poppler'ın `pdftotext` aracı lazım:

```
brew install poppler          # macOS
sudo apt install poppler-utils  # Debian, Ubuntu
```

`pdftotext` yoksa arama yine çalışır, okuma araçları PDF linkini verir.

Claude Code:

```
claude mcp add myk -- python3 /tam/yol/myk_mcp.py
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "myk": {"command": "python3", "args": ["/tam/yol/myk_mcp.py"]}
  }
}
```

## Nasıl çalışıyor

Standart ve yeterlilik listeleri portalda birer sayfa. Sunucu bu iki sayfayı günde en fazla bir kez indirip `~/.cache/myk-mcp` altında tutuyor (`MYK_MCP_CACHE` ile değiştirilebilir). PDF'ler istek gelince indirilip okunuyor, diske yazılmıyor. İki istek arasında en az bir saniye bekleniyor.

Portal sayfalarının yapısı değişirse ayrıştırma bozulur. Testler `tests/` altındaki uydurma örnek HTML'lerle çalışıyor; repoda MYK verisi yok.

```
python3 -m unittest discover -s tests
```

## Haklar

Meslek standartları Resmi Gazete'de yayımlanıyor, yeterlilikler MYK Yönetim Kurulu kararıyla onaylanıyor. Metinlerin hakları MYK'ya ait; sunucu onları yalnızca kullanıcının isteği üzerine portaldan getiriyor ve her sonuçta kaynağı gösteriyor.

Kod MIT lisanslı.
