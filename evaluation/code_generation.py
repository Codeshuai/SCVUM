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
            "Missing LLM API key. Please set DEEPSEEK_API_KEY (or SCVUM_LLM_API_KEY / OPENAI_API_KEY) in your environment or .env file."
        )
    base_url = os.environ.get("DEEPSEEK_BASE_URL") or os.environ.get("APIPILOT_LLM_BASE_URL") or "https://api.deepseek.com"
    return OpenAI(api_key=api_key, base_url=base_url)

# 强制标准输出为 UTF-8
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# deepseek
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
        print(f"llm JSON解析错误: {e}")
        print(text)
        return_content = json.loads(text)
        return return_content

def get_code_lstrip(code, tab_width=4):
    lines = code.split('\n')
    min_indent = len(lines[0]) - len(lines[0].lstrip())
    for line_num, line in enumerate(lines, 1):
        # 跳过空行
        if not line.strip():
            continue
        # 跳过注释行（如果设置）
        if line.lstrip().startswith('#'):
            continue
        # 计算缩进（处理制表符）
        line = line.replace('\t', ' ' * tab_width)  # 制表符转空格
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
            # 处理空行
            if line.strip() == '':
                indented_lines.append('')
                continue
            # 添加缩进
            indented_lines.append(indent_str + line)
    else:
        difference = int_code - int_indent
        for line in lines:
            if line.strip() == '':
                indented_lines.append('')
                continue
            # 减少缩进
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
                # 知识检索
                if item.get('API') == row[0]:
                    replace_dict = {
                        '{{scene}}': item.get('scene'),
                        '{{New API level}}': row[3],
                        '{{Preview API}}': item.get ('API'),
                        '{{Behavior Before}}': item.get('before'),
                        '{{Behavior After}}': item.get('after'),
                        '{{title}}': item.get('title'),
                        '{{advice}}': item.get('advice')
                    }
                    pattern = re.compile("|".join(map(re.escape, replace_dict.keys())))
                    new_prompt = pattern.sub(lambda m: replace_dict[m.group(0)], prompt)
                    # 代码生成
                    infer_result = call_llm(new_prompt, input_code)
                    infer_json = extract_json_blocks(infer_result)
                    adapted_code = infer_json["适配代码"]
                    if row[6] != -1 and adapted_code != "无":
                        adapted_code = indent_code(infer_json["适配代码"], row[6])
                    output_list.append([row[0], infer_json["适配建议"], adapted_code, row[2], row[3]])
                    break
    os.makedirs(os.path.dirname(os.path.abspath(output_csv)), exist_ok=True)
    with open(output_csv, 'w', newline='', encoding='utf-8') as csvfile:
        csv_writer = csv.writer(csvfile)
        csv_writer.writerows(output_list)
    print(f"Code adaptation results saved to: {output_csv}")


if __name__ == '__main__':
    prompt = """[Persona] 你是一个API变更自动适配器，用于将代码中过时的API更新为最新版本的使用方式。 [/Persona]
[Audience] 需要适配的代码及API来自于OpenHarmony的应用。 [/Audience]

[Variable]
    [Preview API]
        [Preview API Name] {{Preview API}} [/Preview API Name]
        [Preview API Behavior] {{Behavior Before}} [/Preview API Behavior]
        [New API Behavior] {{Behavior After}} [/New API Behavior]
        [API usage] {{API usage}} [/API usage]
    [Preview API]
    [API变更场景] {{scene}} [/API变更场景]
    [适配指导]
        {{advice}}
    [/适配指导]
[/Variable]

[Instruction-1 API场景一致性判断]
    [Command-1.1] 阅读给定的代码，生成这段代码的AST结构，字符串的形式。
    [Command-1.2] 再根据生成的AST结构，分析出<Preview API Name>在代码中的使用场景（一句话总结）以及协作API。
    [Command-1.3] 根据<API变更场景>以及Command-2得到的代码中API的使用场景，请你判断代码中的API是否符合变更场景，如果符合则说明需要针对该变更进行适配；否则就是不符合，则不需要适配。
    [IF 不符合变更场景]
        [Command-1.4] 输出以下OUTPUT的json格式，用markdown包裹。不再执行后续的Instruction。注意，整个Instruction-1只有这一个输出，如果是ELSE，则此Instruction无输出。
        [OUTPUT for Instruction-1]
            {
                "适配建议": "与变更场景无关，无需适配",
                "适配代码": "无"
            }
        [/OUTPUT]
    [ELSE]
        [Command-1.5] 执行Instruction-2
[/Instruction-1]

[Instruction-2 适配建议判断]
    [Command-2.1] 根据<适配指导>中的内容，判断当前变更是否需要适配。满足以下两个条件之一：（1）如果<适配指导>中提到了无需适配或类似表达（2）当前代码已满足变更后的要求，则无需适配；否则就需要适配。
    [IF 无需适配]
        [Command-2.2] 输出以下OUTPUT的json格式，用markdown包裹。输出以下内容，不执行后续的Instruction。注意，整个Instruction-2只有这一个输出，如果是ELSE，则此Instruction无输出。
        [OUTPUT for Instruction-2]
            {
                "适配建议": "当前变更无需进行适配",
                "适配代码": "无"
            }
        [/OUTPUT]
    [ELSE]
        [Command-2.3] 执行Instruction-3
[/Instruction-2]

[Instruction-3 API变更自动适配]
	[Command-3.1] 给定的代码是一段使用了<Preview API Name>的<Preview Code>。<Preview API Name>在新版本发生了变化，变化情况如下所示：
		（1）变更行为：{{title}}。
		（2）变更影响：从变更之前“<Preview API Behavior>”变更为“<New API Behavior>”
    [Command-3.2] 根据<适配指导>和<API usage>中的内容制定代码的修改方案，修改方案中考虑两个要求：（1）API的调用方式符合新版本的方式；（2）修改后要保证代码的整体逻辑、整体功能和输出结果不变，与修改前保持一致；
    [Command-3.3] 按照修改方案直接对<Preview Code>修改。
    [Command-3.4] 输出修改后的全部代码，并在修改的代码行同一行后添加注释，注释的格式为：“修改：+解释修改的原因与内容”。如果修改的内容属于某一函数内部具体的代码行，则注释加在该代码行同一行后；如果修改的是整个函数（包括新增函数），则注释加在函数名同一行之后。
    [OUTPUT for Instruction-3 注意：输出以下json格式，用markdown包裹]
            {
                "适配建议": "需要适配",
                "适配代码": "修改后并添加了注释的代码"
            }
    [/OUTPUT]
[/Instruction-3]"""
    parser = argparse.ArgumentParser(description="Stage 2: Knowledge-guided AST/scene reasoning and code adaptation.")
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
