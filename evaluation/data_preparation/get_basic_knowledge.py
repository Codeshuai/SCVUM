import json
import os
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright
from openai import OpenAI
import re

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _get_llm_client():
    api_key = (
        os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("SCVUM_LLM_API_KEY")
        or os.environ.get("APIPILOT_LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    if not api_key:
        raise RuntimeError(
            "Missing LLM API key. Please set DEEPSEEK_API_KEY (or SCVUM_LLM_API_KEY / OPENAI_API_KEY) in your environment or .env file."
        )
    base_url = os.environ.get("DEEPSEEK_BASE_URL") or os.environ.get("APIPILOT_LLM_BASE_URL") or "https://api.deepseek.com"
    return OpenAI(api_key=api_key, base_url=base_url)


def call_llm(system_prompt, user_input):
    client = _get_llm_client()
    response = client.chat.completions.create(
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        stream=False
    )
    return response.choices[0].message.content

def extract_json_blocks(text):
    pattern = r'```json(.*?)```'
    matches = re.findall(pattern, text, re.DOTALL)
    if len(matches) == 0:
        return {}
    else:
        try:
            content = matches[0].strip()
            json_content = json.loads(content)
            return json_content
        except json.JSONDecodeError as e:
            print(f"llm JSON解析错误: {e}")
            print(content)
            return_content = {}
            return return_content

def get_available_divs(page, url_now):
    # 提取所有class==tiledSection的div
    tiledSections = page.eval_on_selector_all(
        "div.tiledSection",
        "elements => elements.map(el => el.outerHTML)"
    )
    prompt = """
[Persona] 你是一个网页提取器，请你根据以上给定的div源码提取所需的属性。[END_OF_Persona]
[Audience] 给定的div源码是关于特定鸿蒙API接口或组件在新版本的变更信息。API就是接口的意思[END_OF_Persona]
[Instruction 属性提取]
    [COMMAND-1] 提取div源码中的有效<文本内容>，即除了html标签之外的其他内容。
    [IF <文本内容>中只有一个英文单词或短语]
        [COMMAND-2] 输出<文本内容>，代表鸿蒙API所在库。输出为OUTPUT中的json格式，用markdown包裹。
        [OUTPUT FOR COMMAND-2]
            {
                "kit": "<文本内容>"
            }
        [END_OF_OUTPUT]
    [ELSE]
        [COMMAND-3] 阅读<文本内容>，请你根据“变更影响”后到“适配建议”之前的内容判断本次变更是否是关于接口的，满足以下3个条件之一时说明不是关于接口的：（1）“变更影响”后到“起始API Level之前”包含“此变更不涉及应用适配”或类似的表达；(2) 只提到了组件，没有提到接口或具体的接口名称；(3) 有“不涉及“、“不涉及接口”或类似的表达；(3) “变更的接口/组件”后到“适配建议”之前的内容提到某一类API，但没指定具体API名称，例如“ArkUI 内置组件属性API”，这种就说明不是关于接口的; 。
        [IF 不是关于接口的]
            [COMMAND-4] 输出"不涉及接口"，输出为OUTPUT中的json格式，用markdown包裹。如果执行了COMMAND-4，则不执行COMMAND-5。
            [OUTPUT FOR COMMAND-4]
                {
                    "title": "不涉及接口"
                }
            [END_OF_OUTPUT]
        [ELSE]
            [COMMAND-5] 请你从<文本内容>中提取七类属性：变更内容、变更原因、适配建议、变更的接口、变更前行为、变更后行为、API版本。输出为OUTPUT中的json格式，用markdown包裹。
            [OUTPUT FOR COMMAND-5]
                {
                    "title": "变更内容，一般是源码中出现的第一句话",
                    "reason": "存在于“变更原因”标签后，“变更影响”标签前的文字",
                    "advice": "存在于“适配建议”标签后的所有文本，包括代码",
                    "API information": [注：需要进行判断，有多少个变更的接口，API information就有多少项
                        {
                            "API": "变更的接口的名称，根据”变更的接口/组件“标签后到适配建议之前的内容进行判断。无论是ArkTs API还是C API都需要。去除名称里的中文，并且名称要包括后面的参数。如果指定了类名，则需要加上类名，格式为：类名.函数名(参数)",
                            "before": "变更前行为，存在于”变更前“标签后；如果没有，则使用变更影响后到起始API Level之前的内容。不同API接口的变更前行为可能不同，需要进行判断",
                            "after: "变更后行为，存在于”变更后“标签后，如果没有，则使用变更影响后到起始API Level之前的内容。不同API接口的变更后行为可能不同，需要进行判断",
                            "API level": "根据“起始API level”标签后到“变更的接口/组件”之间的内容进行判断，如果只有一个，那么API information中的所有API level都是这个；如果有多个，则根据不同的接口名进行分配"
                        }
                    ]
                }
            [END_OF_OUTPUT]
[END_OF_Instruction]
"""
    kit = ''
    entity_list = []
    for tiledSection in tiledSections:
        # 调用大模型提取属性
        if "此变更不涉及应用适配" in tiledSection or "该变更不涉及应用适配" in tiledSection:
            continue
        entity_json = call_llm(prompt, tiledSection)
        entities = extract_json_blocks(entity_json)
        if entities.get('kit'):
            kit = entities['kit']
            print(f"当前kit变为{kit}")
        elif entities.get('title') and entities.get('title') != "不涉及接口":
            entities['kit'] = kit
            entities['url'] = url_now + "#" + entities.get('title')
            entity_list.append(entities)
    return entity_list


def extract_api_changes_with_playwright(url):
    """
    使用 Playwright 提取华为开发者文档的 API 变更信息
    """
    with sync_playwright() as p:
        # 启动浏览器
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        # 导航到目标网页
        print(f"正在访问: {url}")
        page.goto(url, wait_until="networkidle", timeout=30000)
        # 动态获取所有实体
        target_entities = get_available_divs(page, url)
        return target_entities


def save_to_json(API_level, data, output_dir):
    """
    保存数据到JSON文件
    """
    try:
        # 确保输出目录存在
        os.makedirs(output_dir, exist_ok=True)
        # 生成输出文件名
        information_dir = os.path.join(output_dir, "information")
        output_file = os.path.join(information_dir, f"api{API_level}.json")
        # 保存JSON文件
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"数据已保存到: {output_file}")
        print(f"共提取了 {len(data)} 个API变更信息")
        return output_file

    except Exception as e:
        print(f"保存JSON文件时出现错误: {e}")
        return None


def main(version):
    """
    主函数
    """
    api_changes = []
    for url in version.get('url'):
        if version.get('API_level') == 12:
            url1 = "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-targeting-api12-" + url
            api_changes.extend(extract_api_changes_with_playwright(url1))
        url2 = "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-for-all-apps-" + url
        print("开始提取华为开发者文档的API变更信息...")
        # 提取API变更信息
        api_changes.extend(extract_api_changes_with_playwright(url2))

        if not api_changes:
            print("未提取到任何API变更信息")
            return
        # 默认保存到项目统一 data 目录
        data_dir = str(PROJECT_ROOT / "data")
        save_to_json(version.get('API_level'), api_changes, data_dir)


if __name__ == "__main__":
    urls = [
        {
            'API_level': 12,
            'url': ['b071', "b065", "b060", "b035", "b031"]
        },
        {
            'API_level': 13,
            'url': ["b112", "b106"]
        },
        {
            'API_level': 14,
            'url': ["b123sp16"]
        },
        {
            'API_level': 15,
            'url': ["5033", "5032", "5031"]
        },
        {
            'API_level': 18,
            'url': ['5101']
        },
        {
            'API_level': 20,
            'url': ['6001', '6002', '6003', '6004']
        }
    ]
    # for version in urls:
    #     print('提取API' + str(version['API_level']) + "版本知识")
    #     main(version)
    test_urls = {
            'API_level': 12,
            'url': ['b071', "b065", "b060", "b035", "b031"]
        }
    main(test_urls)