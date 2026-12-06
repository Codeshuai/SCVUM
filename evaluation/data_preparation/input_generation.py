import json
from pathlib import Path
from dotenv import load_dotenv
from tqdm import tqdm
import pandas as pd
from openai import OpenAI
import os

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _get_deepseek_client():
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


def _get_glm_client():
    from zai import ZhipuAiClient
    api_key = os.environ.get("ZHIPUAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing ZHIPUAI_API_KEY in environment or .env file.")
    return ZhipuAiClient(api_key=api_key)


# deepseek
def call_llm(system_prompt, user_input):
    client1 = _get_deepseek_client()
    response = client1.chat.completions.create(
        model=os.environ.get("DEEPSEEK_REASONING_MODEL", "deepseek-v4-pro"),
        messages=[
            {"role": "user", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        stream=False,
        reasoning_effort="high",
        extra_body={"thinking": {"type": "enabled"}}
    )
    return response.choices[0].message.content


def call_llm_glm(system_prompt, user_input):
    client2 = _get_glm_client()
    response = client2.chat.completions.create(
        model="glm-5.3",
        messages=[
            {"role": "user", "content": system_prompt},
            {"role": "user", "content": user_input},
        ]
    )
    return response.choices[0].message.content

def gen_code(num):
    knowledge_dir = PROJECT_ROOT / "data" / "knowledge base"
    output_dir = PROJECT_ROOT / "data" / "output"
    os.makedirs(output_dir, exist_ok=True)
    change_log = get_data_from_json(str(knowledge_dir / f"API{num}_change.json"))
    pre_code = []
    suf_code = []
    API_list = []
    for change in tqdm(change_log):
        user_prompt = str(change)

        prompt =  """[Persona] 你是一个鸿蒙代码生成器。 [/Persona]
[Audience] 鸿蒙代码使用的是ArkTs语言或者C++语言 [/Audience]
[Instruction 代码生成]
    [Command-1] 阅读给定API变更信息，其中API字段就是本变更发生变化的API的名称。OH开头的API是c++ API，其余的是ArkTs API。
    [Command-2] 生成两个不同场景下（包含一个需要适配场景，一个不需要适配的场景）在变更前使用该API的代码，以及该代码对变更进行适配后的正确代码。两个场景之间用......分隔
    [Constraint-1] 注意：生成的代码要求是可编译运行的完整代码，代码行数不能少于20行，只输出代码即可，不输出除代码注释外的其余的文字解释。
    [Constraint-2] 对于需要适配的场景：变更后的代码相比变更前在代码上是一定发生了变化的，不能是一样的代码（注释不同其余代码相同也不行），不一样的地方在前面添加注释——“修改：修改原因”。
    [Constraint-3] 每个变更前代码之前一定要有// Before change，每个变更后代码之前一定要有// After change。
    [Command-3] 输出以下OUTPUT的格式，用markdown包裹起来，如果是ArkTs语言的代码用typescript标签，如果是c++代码则用c++标签。意思是如果API是ArkTs语言的开头第一行为```typescript，如果是c++代码开头第一行为```c++。
    [OUTPUT]
        ```typescript/c++
        // Before change
        <code before change>
        // After change
        <code after change>
        ......
        // Before change
        <code before change>
        // After change
        <code after change>
        ```
    [/OUTPUT]
[/Instruction]
"""
        output = call_llm(prompt, user_prompt)
        without_one_prefix = output.removeprefix("""```typescript\n""")
        without_prefix = without_one_prefix.removeprefix("""```c++\n""")
        without_suffix = without_prefix.removesuffix("""```""")
        codes = without_suffix.split("......")
        for code in codes:
            split_code = code.split("// After change")
            pp_code = split_code[0].removeprefix("// Before change")
            API_list.append(change['API'])
            pre_code.append(pp_code)
            if len(split_code) > 1:
                suf_code.append(split_code[1])
    dump_to_csv(str(output_dir / f'API{num}_code.csv'), {'API': API_list, 'Input code': pre_code, 'Ground-truth': suf_code})

def dump_to_csv(path, data):
    df = pd.DataFrame(data)
    df.to_csv(path)

def dump_to_txt(context, txt_path):
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(context)

def dump_to_excel(path, data):
    columns = ["api", "input code", "ground-truth"]
    df = pd.DataFrame(data, columns=columns)
    df.to_excel(path)

def get_data_from_json(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data

if __name__ == '__main__':
    gen_code('14')
    gen_code('18')