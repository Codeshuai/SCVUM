# -*- coding: utf-8 -*-
import argparse
import re
import json
import sys
from pathlib import Path
from openai import OpenAI
import io
import csv
import os
from dotenv import load_dotenv
from tqdm import tqdm

PROJECT_ROOT = Path(__file__).resolve().parent.parent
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


# Enforce UTF-8 standard output and error streams across platforms
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')


def call_llm(system_prompt, user_input):
    client1 = _get_deepseek_client()
    response = client1.chat.completions.create(
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=[
            {"role": "user", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        stream=False
    )
    return response.choices[0].message.content


def get_data_from_json(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data


def get_data_from_txt(txt_path):
    with open(txt_path, 'r', encoding='utf-8') as f:
        data = f.read()
    return data


def extract_json_blocks(text):
    pattern = r'```json(.*?)```'
    matches = re.findall(pattern, text, re.DOTALL)
    try:
        content = matches[0].strip()
        json_content = json.loads(content)
        return json_content
    except (IndexError, json.JSONDecodeError) as e:
        print(f"LLM JSON parsing error: {e}")
        print(text)
        return_content = json.loads(text)
        return return_content


def get_code_lstrip(code, tab_width=4):
    lines = code.split('\n')
    min_indent = len(lines[0]) - len(lines[0].lstrip())
    for _line_num, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if line.lstrip().startswith('#'):
            continue
        line = line.replace('\t', ' ' * tab_width)
        indent = len(line) - len(line.lstrip())
        if indent < min_indent:
            min_indent = indent
        return min_indent


def indent_code(code, indent):
    code_lstrip = get_code_lstrip(code)
    int_code = int(code_lstrip)
    int_indent = int(indent)
    lines = code.split('\n')
    indented_lines = []
    if int_code == int_indent:
        return code
    elif int_code < int_indent:
        difference = int_indent - int_code
        indent_str = ' ' * difference
        for line in lines:
            if line.strip() == '':
                indented_lines.append('')
                continue
            indented_lines.append(indent_str + line)
    else:
        difference = int_code - int_indent
        for line in lines:
            if line.strip() == '':
                indented_lines.append('')
                continue
            indented_lines.append(line[difference:])
    return '\n'.join(indented_lines)


def code_generation(resource_path, position_csv=None, output_csv=None):
    current_dir = os.path.dirname(os.path.abspath(__file__))
    if position_csv is None:
        position_csv = os.path.join(current_dir, 'output', 'position.csv')
    if output_csv is None:
        output_csv = os.path.join(current_dir, 'output', 'adaptation.csv')
    output_list = [['API', 'Advice', 'Adapted_code', 'file_path', 'API_level']]
    with open(position_csv, 'r', encoding='utf-8') as file:
        csv_reader = csv.reader(file)
        next(csv_reader)
        for row in tqdm(csv_reader):
            data = get_data_from_json(os.path.join(resource_path, f"API{row[3]}_change.json"))
            input_code = row[1]
            for item in data:
                # Retrieve change knowledge, impact conditions, and API properties
                if item.get('API') == row[0] or str(item.get('API', '')).removeprefix('function ') == row[0]:
                    replace_dict = {
                        '{{scene}}': str(item.get('scene', '')),
                        '{{New API level}}': str(row[3]),
                        '{{Preview API}}': str(item.get('API', '')),
                        '{{Behavior Before}}': str(item.get('before', '')),
                        '{{Behavior After}}': str(item.get('after', '')),
                        '{{title}}': str(item.get('title', '')),
                        '{{advice}}': str(item.get('advice', '')),
                        '{{API usage}}': json.dumps(item.get('API_usage', {}), ensure_ascii=False),
                    }
                    pattern = re.compile("|".join(map(re.escape, replace_dict.keys())))
                    new_prompt = pattern.sub(lambda m: replace_dict[m.group(0)], prompt)
                    # Dynamic update & patch generation
                    infer_result = call_llm(new_prompt, input_code)
                    infer_json = extract_json_blocks(infer_result)
                    adapted_code = infer_json["adapted_code"]
                    if str(row[6]) != "-1" and adapted_code != "None":
                        adapted_code = indent_code(adapted_code, row[6])
                    output_list.append([row[0], infer_json["adaptation_advice"], adapted_code, row[2], row[3]])
                    break
    os.makedirs(os.path.dirname(os.path.abspath(output_csv)), exist_ok=True)
    with open(output_csv, 'w', newline='', encoding='utf-8') as csvfile:
        csv_writer = csv.writer(csvfile)
        csv_writer.writerows(output_list)
    print(f"Code adaptation results saved to: {output_csv}")


if __name__ == '__main__':
    prompt = """[Persona] You are an automated mobile OS SDK API compatibility adapter responsible for updating incompatible API usages to conform to target OS versions while preserving original application functionality. [/Persona]
[Audience] The target code and SDK APIs belong to mobile OS applications (such as HarmonyOS / OpenHarmony or Android). [/Audience]

[Variable]
    [Preview API]
        [Preview API Name] {{Preview API}} [/Preview API Name]
        [Preview API Behavior] {{Behavior Before}} [/Preview API Behavior]
        [New API Behavior] {{Behavior After}} [/New API Behavior]
        [API usage] {{API usage}} [/API usage]
    [/Preview API]
    [Impact Condition / Change Scenario] {{scene}} [/Impact Condition / Change Scenario]
    [Adaptation Guidance]
        {{advice}}
    [/Adaptation Guidance]
[/Variable]

[Instruction-1: Impact Condition Alignment]
    [Command-1.1] Parse the supplied code context and construct a concise AST/structural representation of the code.
    [Command-1.2] From the structural representation, summarize the concrete usage scenario of <Preview API Name> in one sentence and identify any collaborating APIs in the code.
    [Command-1.3] Align <Impact Condition / Change Scenario> against the extracted code usage evidence to determine whether this concrete API usage satisfies the impact condition. If satisfied, adaptation is required; otherwise, the usage remains compatible without modification.
    [IF the impact condition is NOT satisfied]
        [Command-1.4] Output ONLY the JSON object below wrapped in a ```json Markdown code block, and do not execute subsequent instructions:
        [OUTPUT for Instruction-1]
            {
                "adaptation_advice": "Usage does not satisfy the impact condition; no adaptation required",
                "adapted_code": "None"
            }
        [/OUTPUT]
    [ELSE]
        [Command-1.5] Proceed to Instruction-2.
[/Instruction-1]

[Instruction-2: Adaptation Necessity Assessment]
    [Command-2.1] Check <Adaptation Guidance> against the current code. If either (1) <Adaptation Guidance> explicitly states that no code change is required for this usage, or (2) the current code already satisfies the target SDK requirements, then no adaptation is needed; otherwise adaptation is required.
    [IF no adaptation is required]
        [Command-2.2] Output ONLY the JSON object below wrapped in a ```json Markdown code block, and do not execute subsequent instructions:
        [OUTPUT for Instruction-2]
            {
                "adaptation_advice": "Current usage already conforms to target version behavior; no adaptation required",
                "adapted_code": "None"
            }
        [/OUTPUT]
    [ELSE]
        [Command-2.3] Proceed to Instruction-3.
[/Instruction-2]

[Instruction-3: Step Planning and Patch Generation]
    [Command-3.1] The supplied <Preview Code> invokes <Preview API Name>, which evolved in API {{New API level}} as follows:
        (1) Change Summary: {{title}}.
        (2) Behavioral Impact: Changed from "<Preview API Behavior>" to "<New API Behavior>".
    [Command-3.2] Formulate a modification plan using <Adaptation Guidance> and <API usage> satisfying two requirements: (1) conform to the target SDK's API specification and calling protocol; and (2) preserve the original application logic, side effects, and observable outputs.
    [Command-3.3] Apply the modification plan directly to <Preview Code>.
    [Command-3.4] Output the complete updated code snippet, appending an inline comment on each modified line (or after the function signature if an entire function is added or rewritten) in the format: `// Modified: <explanation of the reason and summary of the change>`.
    [OUTPUT for Instruction-3: wrap the JSON object below in a ```json Markdown code block]
            {
                "adaptation_advice": "Adaptation required",
                "adapted_code": "<complete updated code with inline modification comments>"
            }
    [/OUTPUT]
[/Instruction-3]"""
    parser = argparse.ArgumentParser(description="Stage 2: Impact condition alignment, step planning, and code adaptation.")
    parser.add_argument(
        "--position-csv",
        default=str(Path(__file__).resolve().parent / "output" / "position.csv"),
        help="Input CSV generated by API_position.py",
    )
    parser.add_argument(
        "--resource-dir",
        default=str(PROJECT_ROOT / "data" / "knowledge base"),
        help="Path to the API change knowledge base directory",
    )
    parser.add_argument(
        "--output-csv",
        default=str(Path(__file__).resolve().parent / "output" / "adaptation.csv"),
        help="Output CSV path for adapted code and advice",
    )
    args = parser.parse_args()
    code_generation(args.resource_dir, args.position_csv, args.output_csv)
