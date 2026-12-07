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
        os.environ.get("AMOVE_LLM_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY")
        or os.environ.get("SCVUM_LLM_API_KEY")
        or os.environ.get("APIPILOT_LLM_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or ""
    ).strip()
    if not api_key:
        raise RuntimeError(
            "Missing LLM API key. Please set AMOVE_LLM_API_KEY or DEEPSEEK_API_KEY in your environment or .env file."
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
        print(f"Expanding API change knowledge under kit: {infor_block.get('kit', '')}\n")
        scene_prompt = f"""
                API Change Information:
                Change Summary: {infor_block.get('title')}
                Change Reason: {infor_block.get('reason')}
                Change Impact: {infor_block.get('API information')}
                Adaptation Guidance: {infor_block.get('advice')}
                """
        prompt = """
You are an Impact Condition Inference Agent. Given the API change information:
(1) Infer the concrete impact condition (usage scenario) under which an existing API usage must be updated, summarized in one concise sentence.
(2) Identify any collaborating APIs involved in this change. Return the collaborating API name if present, or "No" if none exists.
(3) Classify the API change into the most appropriate category from `<API Change Type Taxonomy>` below (return `<category>: <sub-case>` or `<category>`).

<API Change Type Taxonomy>
    1 - Interface replacement: (1) deprecated or replaced by another API; (2) API renamed
    2 - Parameter change: (1) parameter count changed; (2) parameter type changed
    3 - Return-value change: (1) bug-inducing; (2) non-bug-inducing
    4 - Invocation change
    5 - Behavioral change: (1) permission change; (2) functionality change; (3) bug fix; (4) exception handling
</API Change Type Taxonomy>

EXAMPLE INPUT:
{
    "kit": "ArkUI",
    "url": "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-for-all-apps-b065",
    "title": "Removing redundant ForEach refreshes when code modifies global variables",
    "reason": "ForEach previously triggered an extra refresh when an old node left the UI tree, causing unexpected side effects when the invoked method modified global variables.",
    "API level": "API 12",
    "API": "ForEach",
    "before": "A refresh occurred when a node was removed from the UI tree.",
    "after": "No extra refresh occurs when a node is removed from the UI tree.",
    "advice": "If a method invoked during node refresh modifies a global variable, adjust the code so that the updated modification preserves the cumulative effect of the previous two refreshes."
}

EXAMPLE JSON OUTPUT:
{
    "scene": "A method invoked during a ForEach node refresh modifies a global variable",
    "collaboration API": "No",
    "change type": "Behavioral change: functionality change"
}
"""
        try:
            scene = call_llm_to_json(prompt, scene_prompt)
        except json.JSONDecodeError:
            scene = {
                'scene': '',
                'collaboration API': '',
                'change type': ''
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
Retrieve and summarize the following six API properties for the specified SDK API (summarize each property in one concise sentence):
full API name, usage pattern, functional description, exceptions and error codes, default parameter values, and type requirements.

EXAMPLE INPUT:
@Event

EXAMPLE JSON OUTPUT:
{
    "full API name": "Event Decorator",
    "usage pattern": "Declare inside a custom component, e.g., @Event eventValue: (value: string) => void.",
    "functional description": "Defines a component event through which a child component passes data to its parent.",
    "exceptions and error codes": "A mismatched event callback signature may cause communication failure.",
    "default parameter values": "Parameter types must be explicitly declared when the callback accepts arguments.",
    "type requirements": "A function type must be declared, typically (value: string) => void."
}
"""
            try:
                new_block['API_usage'] = call_llm_to_json(API_usage_prompt, new_block['API'])
            except json.JSONDecodeError:
                new_block['API_usage'] = {
                    "full API name": "",
                    "usage pattern": "",
                    "functional description": "",
                    "exceptions and error codes": "",
                    "default parameter values": "",
                    "type requirements": ""
                }
            API_json_list.append(new_block)
    dump_dict_to_json_file(os.path.join(knowledge_dir, f"API{API_level}_change.json"), API_json_list)
    return API_json_list


def dump_API_list(API_level):
    API_string = ''
    API_list = []
    api_path = os.path.join(knowledge_dir, f"API{API_level}_change.json")
    knowledge_list = get_data_from_json(api_path)
    for item in knowledge_list:
        API_list.append(item['API'])
    clean_API_list = list(set(API_list))
    for item in clean_API_list:
        API_string += item + '\n'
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
        print("Processing API level " + str(i))
        if os.path.exists(os.path.join(information_dir, f"api{i}.json")):
            # dump_API_json(i, information_dir)
            dump_API_list(i)
