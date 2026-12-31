"""手冊的字型：只下載用到的字，內嵌在頁面裡，離線也看得到。"""
import base64,re,urllib.error,urllib.parse,urllib.request
FONTS={"Chiron Hei HK":(400,500,600,700,900),"Chiron Sung HK":(600,700),"Huninn":(400,)}
LATIN={"Oleo Script":(700,)}  # 只給大號碼用
FONT_CHUNK=600  # 一次要太多字時 Google Fonts 會給整套字型
def data_uri(kind,data): return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as response:
        return response.read()


# 繁中字型沒有的日文漢字、諺文，用風格相近的字型補
FALLBACK={"Chiron Hei HK":{"JP":"Noto Sans JP","KR":"Noto Sans KR"},"Chiron Sung HK":{"JP":"Noto Serif JP","KR":"Noto Serif KR"}}


def font_face(family: str, weight: int, chars: str, source: str | None = None) -> str:
    """一種粗細、一段字的 @font-face。不帶瀏覽器名稱時 Google Fonts 給固定粗細的 TrueType；給瀏覽器的可變字型印成 PDF 會變成很大的輪廓。"""
    query = urllib.parse.urlencode({"family": f"{source or family}:wght@{weight}", "text": chars})
    sheet = download(f"https://fonts.googleapis.com/css2?{query}").decode()
    url = re.search(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", sheet)
    if not url:
        raise SystemExit("下載手冊的字型失敗：Google Fonts 的回應格式變了，回報給引擎的維護者")
    span = ",".join(f"U+{ord(c):X}" for c in chars)
    return f'@font-face{{font-family:"{family}";font-weight:{weight};src:url({data_uri("font/ttf", download(url[1]))});unicode-range:{span}}}\n'


def in_big5(char: str) -> bool:
    try:
        return bool(char.encode("big5hkscs"))
    except UnicodeEncodeError:
        return False


def font_css(text: str, families: dict | None = None) -> str:
    """只下載用得到的字。繁中字型沒有的日文漢字、諺文用同一套設計的日文、韓文字型補；還是沒有的字用電腦上的字型。"""
    chars = "".join(sorted({c for c in text if not c.isspace()} | {chr(c) for c in range(0x21, 0x7F)}))
    extra = "".join(c for c in chars if ord(c) > 0x2E80 and not in_big5(c))
    hangul = "".join(c for c in extra if 0xAC00 <= ord(c) <= 0xD7A3)
    kanji = "".join(c for c in extra if c not in hangul)
    css = ""
    for family, weights in (families or FONTS).items():
        for weight in weights:
            try:
                for i in range(0, len(chars), FONT_CHUNK):
                    css += font_face(family, weight, chars[i:i + FONT_CHUNK])
            except OSError as error:
                raise SystemExit(f"下載手冊的字型失敗（{error}）：確認環境可以連到 fonts.googleapis.com 和 fonts.gstatic.com，"
                              "不能就請使用者開放這兩個網域") from None
            for region, some in (("JP", kanji), ("KR", hangul)):
                try:
                    css += "".join(font_face(family, weight, some[i:i + FONT_CHUNK], FALLBACK[family][region]) for i in range(0, len(some), FONT_CHUNK)) if family in FALLBACK else ""
                except urllib.error.HTTPError as error:
                    if error.code != 400:  # 400＝這種語言也沒有這些字；其他是真的下載失敗
                        raise SystemExit(f"下載手冊的字型失敗（{error}）：再執行一次") from None
                except OSError as error:
                    raise SystemExit(f"下載手冊的字型失敗（{error}）：再執行一次") from None
    return css


