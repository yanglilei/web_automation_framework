import time
from pathlib import Path


def open_smartedu_train_page():
    # 目标页面地址
    url = "https://basic.smartedu.cn/training/2026fjptjswlpx"

    with async_playwright() as pw:
        # 启动Chrome浏览器，headless=True无窗口后台运行
        launch_options = {'args': ['--lang=zh-CN', '--accept-lang=zh-CN,zh;q=0.9,en;q=0.8',
                                   '--disable-features=TranslateUI,LanguageDetection', '--mute-audio',
                                   '--start-maximized',
                                   '--disable-popup-blocking', '--disable-blink-features=AutomationControlled'],
                          'executable_path': 'D:\\PycharmProjects\\webAutomationFramework\\Chrome\\Application\\chrome.exe',
                          'headless': False, 'ignore_default_args': ['--enable-automation']}

        browser = pw.chromium.launch(**launch_options)
        # 新建浏览上下文，伪装正常浏览器，规避网站反爬
        context_options = {
            # 语言设置
            "locale": "zh-CN",
            # 时区设置（可选，根据需要调整）
            "timezone_id": "Asia/Shanghai",
            # 最大化窗口的配置
            "no_viewport": True,
            "ignore_https_errors": True,
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        }
        context_options = {'bypass_csp': True, 'java_script_enabled': True, 'locale': 'zh-CN', 'no_viewport': True,
                           'permissions': ['geolocation'], 'timezone_id': 'Asia/Shanghai',
                           'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36',
                           'viewport': {'height': 1234, 'width': 2194}}
        # ctx = browser.new_context(
        #     user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36",
        #     viewport={"width": 1920, "height": 1080}
        # )
        ctx = browser.new_context(
            **context_options
        )
        page = ctx.new_page()

        try:
            # 访问页面，超时30秒，等待网络空闲再判定加载完成
            print("正在加载页面...")
            page.goto(url, timeout=30000, wait_until="domcontentloaded")
            time.sleep(2)

            # 输出页面信息
            print(f"页面标题：{page.title()}")
            print(f"实际跳转地址：{page.url}")

            # 可选：全屏截图
            page.screenshot(path="智慧教育页面截图.png", full_page=True)
            print("截图已保存到当前文件夹")

            # 可选：导出网页源代码
            html = page.content()
            with open("page源码.html", "w", encoding="utf-8") as f:
                f.write(html)

            # 页面停留5秒后关闭，不需要可删掉
            time.sleep(5)

        except Exception as err:
            print(f"访问失败：{err}")
        finally:
            # 释放浏览器资源
            ctx.close()
            browser.close()


import asyncio
from playwright.async_api import async_playwright


async def visit_smart_edu():
    target_url = "https://basic.smartedu.cn/training/2026fjptjswlpx"

    async with async_playwright() as p:
        # 启动浏览器，headless=False显示窗口，True后台运行
        # 启动Chrome浏览器，headless=True无窗口后台运行
        launch_options = {'args': ['--lang=zh-CN', '--accept-lang=zh-CN,zh;q=0.9,en;q=0.8',
                                   '--disable-features=TranslateUI,LanguageDetection', '--mute-audio',
                                   '--start-maximized',
                                   '--disable-popup-blocking', '--disable-blink-features=AutomationControlled'],
                          'executable_path': 'D:\\PycharmProjects\\webAutomationFramework\\Chrome\\Application\\chrome.exe',
                          'headless': False, 'ignore_default_args': ['--enable-automation']}
        browser = await p.chromium.launch(**launch_options)
        context_options = {'bypass_csp': True, 'java_script_enabled': True, 'locale': 'zh-CN', 'no_viewport': True,
                           'permissions': ['geolocation'], 'timezone_id': 'Asia/Shanghai',
                           'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36',
                           'viewport': {'height': 1234, 'width': 2194}}
        # 创建浏览器上下文，模拟真实浏览器
        # context = await browser.new_context(
        #     user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36",
        #     viewport={"width": 1920, "height": 1080}
        # )
        context = await browser.new_context(**context_options)

        page = await context.new_page()

        try:
            print("开始访问页面...")
            # 跳转页面，等待网络空闲
            await page.goto(
                target_url,
                timeout=30000,
                wait_until="networkidle"
            )
            await asyncio.sleep(2)

            # 页面基础信息
            print(f"页面标题: {await page.title()}")
            print(f"当前真实URL: {page.url}")

            # 全屏截图
            await page.screenshot(path="智慧教育异步截图.png", full_page=True)
            print("截图保存完成")

            # 获取网页源码保存本地
            html_content = await page.content()
            with open("async_page.html", "w", encoding="utf-8") as f:
                f.write(html_content)

            # 页面停留5秒再关闭
            await asyncio.sleep(5)

        except Exception as e:
            print(f"访问出错：{str(e)}")
        finally:
            # 关闭资源
            await context.close()
            await browser.close()


# if __name__ == "__main__":
    # 异步主函数执行
    # asyncio.run(visit_smart_edu())


from docx import Document
from typing import Tuple, List


def read_word(doc_path: str) -> Tuple[str, List[str]]:
    """
    读取Word文档，第一段落为标题，剩余所有段落组成正文数组
    :param doc_path: str 文档本地文件路径
    :return: tuple (title: str, content_paragraphs: list[str])
        title：文档首段标题
        content_paragraphs：正文每一段文字组成的列表
    """
    # 打开文档
    document = Document(doc_path)
    # 提取所有非空段落文本（自动过滤空白空行）
    all_text = []
    for para in document.paragraphs:
        text = para.text.strip()
        if text:
            all_text.append(text)

    # 文档无内容处理
    if len(all_text) == 0:
        return "", []

    # 第一段=标题，剩下全部为正文
    title = all_text[0]
    content = all_text[1:]
    return title, content

def find_target_file(dir_name: Path, file_name):
    for file in dir_name.iterdir():
        if file.name.startswith(file_name):
            return file
    return None

# 测试示例
if __name__ == "__main__":
    # path = f"C:\\Users\\lovel\\Desktop\\荔城培训总结\\13015997375_方智雄_高中体育与健康_培训总结.docx"
    # doc_title, doc_content = read_word(path)
    # print("=== 文档标题 ===")
    # print(doc_title.strip())
    # print("\n=== 正文段落列表 ===")
    # for p in doc_content:
    #     print(p)

    path = Path(f"C:\\Users\\lovel\\Desktop\\荔城培训总结\\")
    file = find_target_file(path, "13015997375")
    print(str(file))

