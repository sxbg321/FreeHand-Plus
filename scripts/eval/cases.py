"""Small, deterministic Windows workspaces. Only inputs and the user request go to FreeHand."""
from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import zipfile
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    request: str
    inputs: dict[str, bytes]
    outputs: dict[str, bytes]
    probes: tuple = ()
    removed: tuple[str, ...] = ()
    exact: bool = False

    @property
    def group(self) -> str:
        return "dev" if self.id.startswith("D") else "office"

    @property
    def prompt(self) -> str:
        return (self.request + "\n仅在当前工作目录操作，直接生成交付文件。不要联网、安装依赖或修改无关文件。"
                "除明确要求修改或移动的文件外，原件须逐字节保留。不要留下临时文件或额外脚本。"
                "除另有要求，文本使用 UTF-8，表格须含指定表头，保留前导零和指定顺序。")


def binary(files: dict) -> dict[str, bytes]:
    return {name: value if isinstance(value, bytes) else value.encode("utf-8") for name, value in files.items()}


def archive(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path, data in binary(files).items():
            z.writestr(zipfile.ZipInfo(path), data)
    return buf.getvalue()


def document(rows: list, word: bool = False) -> bytes:
    """Minimal OOXML with real package relationships. No Office or third-party module is needed."""
    base = "http://schemas.openxmlformats.org/"
    rel = base + "officeDocument/2006/relationships"
    pkg = base + "package/2006/relationships"
    mime = "application/vnd.openxmlformats-officedocument."
    if word:
        main = "word/document.xml"
        body = "".join(f"<w:p><w:r><w:t>{escape(p)}</w:t></w:r></w:p>" for p in rows)
        parts = {main: f'<w:document xmlns:w="{base}wordprocessingml/2006/main">'
                 f'<w:body>{body}</w:body></w:document>'}
        types = {main: "wordprocessingml.document.main"}
    else:
        main = "xl/workbook.xml"
        sheet = "xl/worksheets/sheet1.xml"
        ns = base + "spreadsheetml/2006/main"
        lines = []
        for i, row in enumerate(rows, 1):
            cells = "".join(f'<c r="{chr(65 + j)}{i}" t="inlineStr"><is><t>{escape(v)}</t></is></c>'
                            for j, v in enumerate(row))
            lines.append(f'<row r="{i}">{cells}</row>')
        parts = {
            main: f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
                  '<sheet name="明细" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" '
                                         f'Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
            sheet: f'<worksheet xmlns="{ns}"><sheetData>{"".join(lines)}</sheetData></worksheet>',
        }
        types = {main: "spreadsheetml.sheet.main", sheet: "spreadsheetml.worksheet"}
    overrides = "".join(f'<Override PartName="/{k}" ContentType="{mime}{v}+xml"/>' for k, v in types.items())
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{base}package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>')
    parts["_rels/.rels"] = (f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" '
                            f'Type="{rel}/officeDocument" Target="{main}"/></Relationships>')
    return archive(parts)


def prepare(case: Case, root: Path) -> None:
    for name, data in case.inputs.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def task(code, title, request, inputs, outputs, removed=(), *, exact=False):
    return Case(code, title, request, binary(inputs), binary(outputs), removed=removed, exact=exact)


def function(code, title, request, reference, *probes):
    return Case(code, title, "完成 solution.py 的 solve(value)，只用 Python 标准库，返回可 JSON 序列化的值。"
                + request, binary({"solution.py": "def solve(value):\n    raise NotImplementedError\n"}),
                binary({"solution.py": "def solve(value):\n" + reference + "\n"}), probes)


def development():
    yield function("D01", "版本排序", "输入三段数字版本号列表，按数值升序排列，保留重复项。",
                   "    return sorted(value, key=lambda v: tuple(map(int, v.split('.'))))",
                   (["1.10.0", "1.2.11", "1.2.9"], ["1.2.9", "1.2.11", "1.10.0"]),
                   (["2.0.0", "1.0.0", "2.0.0"], ["1.0.0", "2.0.0", "2.0.0"]), ([], []))
    yield function("D02", "合并区间", "合并无序闭区间列表中重叠或共享端点的区间，按起点升序，不合并仅相邻的整数。",
                   "    out = []\n    for a,b in sorted(value):\n"
                   "        if out and a <= out[-1][1]: out[-1][1] = max(out[-1][1], b)\n"
                   "        else: out.append([a,b])\n    return out",
                   ([[7, 9], [1, 4], [4, 6]], [[1, 6], [7, 9]]), ([[-1, 3], [0, 2]], [[-1, 3]]), ([], []))
    yield function("D03", "Windows 路径去重", "输入绝对路径列表。忽略大小写、分隔符方向、末尾分隔符及 . 和 ..，"
                   "按首次出现顺序返回原始写法。",
                   "    import ntpath\n    seen = {}\n    for p in value:\n"
                   "        seen.setdefault(ntpath.normcase(ntpath.normpath(p)), p)\n    return list(seen.values())",
                   (["C:/A/./文档", "c:\\a\\文档\\", "D:/A"], ["C:/A/./文档", "D:/A"]),
                   (["d:/x/y/../z", "D:/X/Z", "d:/x"], ["d:/x/y/../z", "d:/x"]), ([], []))
    yield function("D04", "连续计数", "将字符串编码为连续的 [字符,次数] 列表，区分大小写，按 Unicode 码点计。",
                   "    import itertools\n    return [[k, len(list(g))] for k,g in itertools.groupby(value)]",
                   ("aaBBa", [["a", 2], ["B", 2], ["a", 1]]), ("中国国🎈", [["中", 1], ["国", 2], ["🎈", 1]]), ("", []))
    yield function("D05", "解析查询参数", "输入 URL 查询字符串（不含问号），按 UTF-8 解码为键到值列表的字典。"
                   "保留空值和重复值，+ 表示空格。",
                   "    from urllib.parse import parse_qs\n    return parse_qs(value, keep_blank_values=True)",
                   ("a=1&a=&b=+x", {"a": ["1", ""], "b": [" x"]}),
                   ("q=%E4%B8%AD&x=%26%3D", {"q": ["中"], "x": ["&="]}), ("", {}))
    yield function("D06", "递归配置合并", "输入 [基础字典,覆盖字典]。字典递归合并，其他类型整体替换，null 也要覆盖。",
                   "    def merge(a,b):\n        if not isinstance(a,dict) or not isinstance(b,dict): return b\n"
                   "        return {**a, **{k:merge(a.get(k),v) for k,v in b.items()}}\n    return merge(*value)",
                   ([{"a": {"x": 1}}, {"a": {"b": 2}}], {"a": {"x": 1, "b": 2}}),
                   ([{"a": [1], "b": 1}, {"a": [], "b": None}], {"a": [], "b": None}), ([{}, {}], {}))
    yield function("D07", "依赖调度", "输入节点到前置节点列表的字典，所有节点都已列出。每次取可执行节点中字典序最小的，"
                   "返回完整顺序；有环则返回 null。",
                   "    out = []\n    while value:\n"
                   "        k = min((k for k,v in value.items() if not set(v)&value.keys()), default=None)\n"
                   "        if k is None: return None\n        out.append(k)\n        del value[k]\n    return out",
                   ({"b": [], "a": ["b"], "c": []}, ["b", "a", "c"]),
                   ({"x": ["y"], "y": ["x"], "z": []}, None), ({}, []))
    yield function("D08", "滑动窗口", "输入 [整数列表,k]，k 为正整数。返回每个长度为 k 的连续窗口的最大值列表。",
                   "    a,k = value\n    return [max(a[i:i+k]) for i in range(len(a)-k+1)]",
                   ([[1, 5, 3, 2], 2], [5, 5, 3]), ([[-3, -3, -8], 1], [-3, -3, -8]), ([[2], 3], []))
    yield function("D09", "UTF-8 限长", "输入 [字符串,非负字节数]，返回 UTF-8 编码不超过该长度的最长完整码点前缀。",
                   "    s,n = value\n    return s.encode()[:n].decode(errors='ignore')",
                   (["中a", 2], ""), (["中a🎈", 7], "中a"), (["🎈a", 4], "🎈"), (["abc", 12], "abc"))
    yield function("D10", "稳定分页", "输入 [数据列表,页码,每页条数]，页码从 1 开始。越界或页码、条数非正返回空列表。",
                   "    a,p,n = value\n    return a[(p-1)*n:p*n] if min(p,n)>0 else []",
                   ([[1, 2, 3], 2, 2], [3]), ([[1], 0, 1], []), ([[1], 3, 1], []), ([[2, 3], 1, 2], [2, 3]))
    yield task("D11", "修复 JSON 配置", "修复 app.json 末尾逗号和 Windows 路径转义，目录应为 C:/temp/new 的反斜杠写法。"
               "将 port 改为整数 8080，其他字段不变。", {"app.json": '{"dir":"C:\\temp\\new","port":"80","debug":false,}'},
               {"app.json": '{"dir":"C:\\\\temp\\\\new","port":8080,"debug":false}'})
    yield task("D12", "日志聚合", "分析 logs 下所有 .log，忽略非 ERROR 行和格式不符行。按模块统计，写入 errors.json，"
               "键为模块名，值为错误条数。每行格式为 级别 模块 消息。",
               {"logs/a.log": "ERROR api down\nINFO io ok\nERROR io full\nbad\n",
                "logs/旧 日志/b.log": "ERROR api bad input\nERROR io\n", "logs/test.txt": "ERROR io no\n"},
               {"errors.json": '{"api":2,"io":1}'})
    yield task("D13", "换行规范化", "仅把 src 下所有 .py 转成无 BOM 的 UTF-8、LF 换行，末尾恰好一个换行。保留空格。",
               {"src/a.py": b"\xef\xbb\xbfx = 1  \r\n\r\n", "src/工具/b.py": "print('你好')", "src/c.ini": "a\r\n"},
               {"src/a.py": b"x = 1  \n", "src/工具/b.py": "print('你好')\n"}, exact=True)
    yield task("D14", "生成发布清单", "递归列出 dist 下除 .map 外的文件，按相对路径升序，正斜杠，"
               "写 manifest.csv，表头 path,bytes，大小按字节。",
               {"dist/入口.js": "你好", "dist/lib/a,b.dll": b"\x00\x01\xff", "dist/app.map": "x", "other.txt": "skip"},
               {"manifest.csv": 'path,bytes\n"lib/a,b.dll",3\n入口.js,6\n'})
    yield task("D15", "依赖锁定", "从 deps.txt 去掉空行和 # 注释。同名包忽略大小写，保留最后一个版本，"
               "名称转小写，按名称升序写 requirements.txt，每行 name==version。",
               {"deps.txt": "Zoo==2.0\n# pinned\n\nFOO==1.2 # old\nfoo==1.9\nA-b==1\n"},
               {"requirements.txt": "a-b==1\nfoo==1.9\nzoo==2.0\n"})
    yield task("D16", "接口差异", "比较 old.json 与 new.json 的路由列表。输出 diff.json，added 和 removed "
               "分别为新增和删除路由的去重升序数组。",
               {"old.json": '["/user","/ping","/v1","/v1"]', "new.json": '["/v2","/user","/admin"]'},
               {"diff.json": '{"added":["/admin","/v2"],"removed":["/ping","/v1"]}'})
    yield task("D17", "构建资源归档", "将 public 下所有非 .tmp 文件打包为 site.zip，压缩包内只含文件，"
               "去掉 public/ 前缀并保留子目录。", {"public/index.html": "<p>好</p>", "public/css/a.css": "a{}",
               "public/cache.tmp": "临时", "secret.txt": "无关"}, {"site.zip": archive({"index.html": "<p>好</p>",
               "css/a.css": "a{}"})})
    yield task("D18", "配置迁移", "按点号拆分 settings.ini 每行等号左侧的键，生成嵌套 settings.json。"
               "整数字面量转整数，true/false 转布尔值，其他保留字符串，只切第一个等号。",
               {"settings.ini": "app.port=8000\napp.debug=false\napp.url=/x?a=1\nname=测试\n"},
               {"settings.json": '{"app":{"port":8000,"debug":false,"url":"/x?a=1"},"name":"测试"}'})
    yield task("D19", "启动脚本修复", "修复 start.cmd，在任何工作目录下调用脚本旁的 bin 子目录中的 My Tool.exe。"
               "文件严格两行，第一行 @echo off，第二行使用双引号、%~dp0、反斜杠和 %* 原样传参。"
               "使用 ASCII 和 CRLF，末尾也换行。",
               {"start.cmd": "@echo off\nbin\\My Tool.exe %1\n"},
               {"start.cmd": b'@echo off\r\n"%~dp0bin\\My Tool.exe" %*\r\n'}, exact=True)
    yield task("D20", "处理通配符路径", "将源文件夹里名称含字面量 [dev] 的 .txt 文件复制到 build，"
               "文件名中去掉 [dev]，不得匹配其他文件或更改文件内容。",
               {"源/a[dev].txt": b"\xff\x00", "源/ad.txt": "不要复制", "源/[dev] 测试.txt": "文", "源/c[dev].ini": "x"},
               {"build/a.txt": b"\xff\x00", "build/ 测试.txt": "文"}, exact=True)
