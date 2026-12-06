from openai import OpenAI
import os
import json
from pathlib import Path
from dotenv import load_dotenv
from tqdm import tqdm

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


def call_llm_to_json(system_prompt, user_input):
    client = _get_llm_client()
    response = client.chat.completions.create(
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        response_format={
            'type': 'json_object'
        }
    )
    return json.loads(response.choices[0].message.content)

def get_data_from_json(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data

def dump_dict_to_json_file(json_path, dict_info):
    json_info = json.dumps(dict_info, ensure_ascii=False, indent=4)
    with open(json_path, 'w', encoding='utf-8') as f:
        f.write(json_info)

def dump_API_json(API_level, information_DIR):
    api_path = os.path.join(information_DIR, f"api{API_level}.json")
    data = get_data_from_json(api_path)
    API_json_list = []
    for infor_block in tqdm(data):
        print("当前正在扩展" + infor_block.get('kit') + "下的变更知识\n")
        scene_prompt = f"""
                API变更信息：
                变更行为: {infor_block.get('title')}
                变更理由: {infor_block.get('reason')}
                变更影响: {infor_block.get('API information')}
                适配指导: {infor_block.get('advice')}
                """
        prompt = """
你是一个场景推理代理，下面我将给你API变更信息。(1) 请你从这些API变更信息中推理出该变更的场景，用一句话总结。
(2) 请你从这些API变更信息中找出与该API协作的其他API。如果存在协作API，则输出协作API的名字；如果不存在，则输出NO
(3) 请你依据API变更信息从以下<API变更类型分类>"中选择一个最贴切的输出，只需输出数字后面的名称加上满足的情况之一即可。
<API变更类型分类>
    1-接口替换：满足以下两种情况之一：1）原始API被废弃，实现相同行为需替换为其他API；2）原始API更名
    2-接口参数变更：满足以下两种情况之一：1）参数数量发生改变；2）参数数量不发生改变，参数类型改变
    3-接口返回值变更：满足以下两种情况之一：1）产生代码bug；2）不产生代码bug
    4-接口调用方式变更
    5-接口行为变更：满足以下两种情况之一：1）权限改变；2）功能变更；3）问题修复； 4）异常处理
</API变更类型分类>

EXAMPLE INPUT:
{
    "kit": "ArkUI",
    "url": "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-for-all-apps-b065#优化状态变量场景下foreach的冗余刷新行为",
    "title": "优化状态变量场景下ForEach的冗余刷新行为",
    "reason": "开发者使用ForEach，在旧节点下树的时候会被刷新一次，属于规格外的行为，当刷新调用方法中存在对全局变量的修改时会发生异常。",
    "API level": "API 9",
    "API": "ForEach",
    "before": "开发者在使用ForEach时，节点下树的时候会被刷新一次。",
    "after": "开发者在使用ForEach时，节点下树的时候不会被刷新。",
    "advice": "之前使用ForEach涉及节点刷新时调用的方法存在对全局变量值修改的，需要根据具体情况对代码进行相应的修改，使当前修改等效于原来的两次修改叠加，以保证效果不变。"
}

EXAMPLE JSON OUTPUT:
{
    "scene": "使用ForEach涉及节点刷新时调用的方法存在对全局变量值修改",
    "collaboration API": "No",
    "change type": "接口行为变更：功能变更",
}
"""
        try:
            scene = call_llm_to_json(prompt, scene_prompt)
        except json.JSONDecodeError as e:
            scene = {
                'scene': '',
                'collaboration API': '',
                'API usage': []
            }
        base_info = infor_block.copy()
        base_info.pop('API information', None)
        base_info["scene"] = scene.get('scene')
        base_info["collaboration API"] = scene.get('collaboration API')
        base_info["change type"] = scene.get('change type')
        API_json = infor_block['API information']
        for item in API_json:
            new_block = base_info.copy()
            new_block['API'] = item['API']
            new_block['before'] = item['before']
            new_block['after'] = item['after']
            API_usage_prompt = """
获取指定的API在API全称、使用方式、功能描述、异常处理和错误码、参数默认值以及类型要求七个方面的信息(每个方面都用一句话总结)。

EXAMPLE INPUT:
@Event

EXAMPLE JSON OUTPUT:
{
    "API全称": "Event Decorator",
    "使用方式": "在自定义组件中声明，例如 @Event eventValue: (value: string) => void",
    "功能描述": "用于定义组件的事件，子组件通过此事件向父组件传递数据。",
    "异常处理和错误码": "事件回调函数类型不匹配可能导致通信失败。",
    "参数默认值": "函数本身有参数时需声明参数类型。",
    "类型要求": "必须声明类型，通常是函数类型，例如 (value: string) => void"
}
"""
            try:
                new_block['API_usage'] = call_llm_to_json(API_usage_prompt, new_block['API'])
            except json.JSONDecodeError as e:
                new_block['API_usage'] = {
                    "API全称": "",
                    "使用方式": "",
                    "功能描述": "",
                    "异常处理和错误码": "",
                    "参数默认值": "",
                    "类型要求": ""
                }
            API_json_list.append(new_block)
    dump_dict_to_json_file(os.path.join(knowledge_dir, f"API{API_level}_change.json"), API_json_list)
    return  API_json_list

def dump_API_list(API_level):
    API_string = ''
    API_list = []
    api_path = os.path.join(knowledge_dir, f"API{API_level}_change.json")
    knowledge_list = get_data_from_json(api_path)
    for item in knowledge_list:
        API_list.append(item['API'])
    clean_API_list = list(set(API_list))
    for item in clean_API_list:
        API_string += item+ '\n'
    clean_API_string = API_string.rstrip('\n')
    dump_to_txt(clean_API_string, os.path.join(knowledge_dir, f"API{API_level}_list.txt"))

def dump_to_txt(context, txt_path):
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(context)

if __name__ == '__main__':
    data_dir = PROJECT_ROOT / "data"
    information_dir = str(data_dir / "information")
    knowledge_dir = str(data_dir / "knowledge base")
    for i in range(12, 21):
        print("处理API" + str(i))
        if os.path.exists(os.path.join(information_dir, f"api{i}.json")):
            # dump_API_json(i, information_dir)
            dump_API_list(i)