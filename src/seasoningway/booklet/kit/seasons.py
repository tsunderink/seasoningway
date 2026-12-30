"""四季的顏色。theme.json 寫 "season"；要微調再用 "colors" 蓋掉個別幾個。
winter 是使用者看過第 13 版說「像春天」之後改的；spring 就是那一版的顏色。summer、autumn 還沒給使用者看過，第一次用先給他看一頁。
tint 開頭的是水彩用的三個顏色（底、深、淺）。"""
def rgb(*h): return [tuple(int(x[i:i+2],16) for i in(1,3,5)) for x in h]
KEYS="main deep accent box ink bubble capsule shadow tip pale paper star moon road order".split()
def S(cols,**t): return dict(zip(KEYS,cols.split()),**{k:rgb(*v.split()) for k,v in t.items()})
SEASONS=dict(
 # 雪白、霧藍、冷杉綠，暖紅點綴
 winter=S("#1f5f6e #1c4a5e #b8502c #a83f55 #23406a #e4eef5 #eef3f8 #b9cfe2 #e9f0f5 #c3d8e4 #fcfcfa #dfebf3 #e3eef6 #4f6577 #9e3a18",
  badge="#467086 #28526a #7096a8",leaf1="#5c8a80 #2e6262 #96b6a8",leaf2="#548284 #2a5a62 #8cacaa",wash1="#d4e2ec #bcd1e0 #e6eef4",wash2="#dfe8ee #ccdae4 #eef3f6",page="#dee8f0 #ccdbe7 #ecf2f7",sea="#c4d9e6 #acc7d9 #d8e6ee",land="#fcfdfe #f0f5f9 #ffffff"),
 # 嫩綠、粉紅、淡黃
 spring=S("#22784a #1d5a47 #c4501e #c2447c #2d2a68 #f3efbd #f0dff1 #e59cc6 #fbe0c0 #a9d4b1 #fcfcfa #dce554 #f7ec92 #5a4438 #9e2c08",
  badge="#30621e #184e17 #436d22",leaf1="#96c660 #4a9c5c #d6e278",leaf2="#78ba78 #3c8c68 #bed682",wash1="#cce4ea #b2d4e0 #e2f0f2",wash2="#c4dca0 #a6cc82 #d8e8be",page="#cee8e2 #bcded8 #def0eb",sea="#cce4ea #b2d4e0 #e2f0f2",land="#f6faea #e8f2d2 #fcfdf6"),
 # 海藍、白、珊瑚
 summer=S("#0f6a86 #12506b #c8472a #c9484f #1d3f6e #fdf3c9 #e6f4f5 #a7d8dc #fdeed2 #bfe3e4 #fcfcfa #fbe58a #fbe9a0 #4f6d78 #a03312",
  badge="#2f86a0 #1a6480 #62acc0",leaf1="#5aae78 #2c8460 #a2d08c",leaf2="#4ca286 #26786a #92c8a4",wash1="#c8e8ee #a8d8e2 #e0f3f5",wash2="#fbeec4 #f6e2a4 #fdf6dc",page="#d2edf0 #bce2e8 #e6f5f6",sea="#bfe3ec #9fd3e0 #d8eff3",land="#fffaea #fbf0d2 #fffdf6"),
 # 楓紅、銀杏黃、栗褐
 autumn=S("#7a4a1e #5c3a22 #b8431f #a63a3a #4a2a3c #fbedc6 #f8ebe2 #e6bfa0 #fbe6cb #ecd2a8 #fcfbf7 #f4d678 #f8e2a0 #6b5344 #96300f",
  badge="#a0582c #7c3e20 #c08850",leaf1="#dc8c3c #be5a2c #f0c064",leaf2="#c85038 #9c342c #e69660",wash1="#f8e4c4 #f2d2a4 #fcf0dc",wash2="#f6dccc #eec6b0 #fbeee4",page="#f8ead6 #f2dcbe #fcf4e8",sea="#cfdfe4 #b8ced6 #e2ecee",land="#fefaf0 #f8eedb #fffdf8"))
