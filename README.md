# PTA 题目集下载工具

用 Python 和 Selenium 将你在 PTA 中有权查看的题目集保存为 PNG 截图、Markdown 和 PDF，方便离线复习或打印。

- 按日期范围、题目集名称关键词筛选，也可以直接指定题目页面链接。
- 对题型页面截取整页长图，函数题和编程题有详情页时逐题截图。
- 每个题目集单独保存，导出多份时还会生成 `_全部作业合集.md` 和 `_全部作业合集.pdf`。

## 快速开始

需要 Python 3.10 或更高版本，以及 Google Chrome。在项目目录中打开 PowerShell，运行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item config.example.json config.json
.\run.bat
```

配置文件只需在首次使用时复制。安装完成后，也可以双击 `run.bat` 启动。第一次启动时，Selenium 可能需要联网下载 ChromeDriver。

程序提示输入 PTA 账号时，直接按回车即可在打开的 Chrome 窗口中手动登录。也可以在终端输入账号和密码，密码输入时不会回显。若 PTA 要求验证，请在浏览器中完成。

## 选择题目集

### 按日期和关键词筛选

保持 `urls` 为空。`start_date` 和 `end_date` 都留空时，程序会在终端询问日期，直接回车表示该端不限。也可以在 `config.json` 中预设日期，格式为 `YYYY-MM-DD`。

`problem_set_keyword` 用来匹配题目集名称。`only_done` 默认为 `true`，会跳过能确认尚未作答的题目集。设为 `false` 可查看所有符合其他筛选条件的题目集。

### 指定题目页面链接

将浏览器中复制的 PTA 题型页或题目详情页链接填入 `config.json` 的 `urls` 数组。只要数组中有链接，程序就会按指定链接下载，跳过日期和关键词筛选。下面是一个示例，请替换成实际链接。

```json
{
  "urls": ["https://pintia.cn/problem-sets/12345/exam/problems/type/2"]
}
```

如需调整截图前的等待时间，可修改 `request_interval`，单位为秒。如果 ChromeDriver 无法自动安装，可将与 Chrome 匹配的 `chromedriver.exe` 放到项目目录，或在 `chromedriver_path` 中指定它的路径。

## 导出结果

按日期筛选的结果保存在 `screenshots/<开始日期>_to_<结束日期>/`，未限定的一端用 `all` 表示。指定链接的结果保存在 `screenshots/manual_<时间戳>/`。下图是单个题目集的导出目录。

```text
screenshots/2025-01-01_to_all/
├── 示例题目集.md
├── 示例题目集.pdf
└── assets/
    └── 示例题目集/
        └── 01.png
```

Markdown 通过相对路径引用 `assets/` 中的截图，移动时请一起保留。PDF 可单独打开。题目正文以截图形式保存。

`config.json` 和下载结果均由 Git 忽略。请仅下载自己有权访问的内容，分享导出文件前请确认题目内容和页面中可能出现的账号信息可以公开。

## 想法来源

本项目的想法参考了 [youshouldkm 的 CSDN 文章](https://blog.csdn.net/youshouldkm/article/details/156238843)。
