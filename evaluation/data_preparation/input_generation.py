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


def _get_glm_client():
    from zai import ZhipuAiClient
    api_key = os.environ.get("ZHIPUAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing ZHIPUAI_API_KEY in environment or .env file.")
    return ZhipuAiClient(api_key=api_key)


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

        prompt = """[Persona] You are a mobile application benchmark code generator for SDK API evolution. [/Persona]
[Audience] Target mobile application source files are written in ArkTS/TypeScript or C++ (or Java/Kotlin for Android tasks). [/Audience]
[Instruction: Benchmark Code Synthesis]
    [Command-1] Read the supplied API change specification, where the `API` field identifies the changed SDK API. APIs prefixed with `OH_` are Native C/C++ APIs; others are ArkTS/TypeScript APIs.
    [Command-2] Generate pre-upgrade code using this API and its corresponding target-version reference code across two distinct scenarios (one positive scenario where impact conditions are satisfied and adaptation is required, and one negative scenario where the usage remains compatible without adaptation). Separate the two scenarios with `......`.
    [Constraint-1] Each generated program must be complete, self-contained, and compilable with at least 20 lines of code. Output code only, with no prose explanations outside code comments.
    [Constraint-2] For the positive scenario requiring adaptation: the post-change code must contain a substantive code modification compared with the pre-change code (comment-only differences are invalid), annotated with an inline comment `// Modified: <reason for modification>`.
    [Constraint-3] Precede every pre-upgrade snippet with `// Before change` and every post-upgrade reference snippet with `// After change`.
    [Command-3] Wrap the output in a Markdown code block using the `typescript` language tag for ArkTS code or `c++` for Native C++ code:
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
        without_one_prefix = output.removeprefix("```typescript\n")
        without_prefix = without_one_prefix.removeprefix("```c++\n")
        without_suffix = without_prefix.removesuffix("```")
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
