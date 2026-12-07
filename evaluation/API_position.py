from openai import OpenAI
import argparse
import os
import re
import json
from pathlib import Path
import pandas as pd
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


def _get_qwen_client():
    api_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing DASHSCOPE_API_KEY in environment or .env file.")
    base_url = os.environ.get("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    return OpenAI(api_key=api_key, base_url=base_url)


def read_API_list(start_level, end_level, resource_path):
    start_num = int(start_level)
    end_num = int(end_level)
    API_list = []
    API_level_list = []
    if start_num < 12:
        start = 12
    elif start_num == end_num:
        start = end_num
    else:
        start = start_num + 1
    for i in range(start, end_num + 1):
        if i != 16 and i != 17 and i != 19:
            with open(os.path.join(resource_path, f"API{i}_list.txt"), 'r', encoding='utf-8') as file:
                lines = file.readlines()
                lines = [line.strip() for line in lines]
                API_list.extend(lines)
            for _level in range(len(lines)):
                API_level_list.append(i)
    return [API_list, API_level_list]


def call_llm(system_prompt, user_input):
    client1 = _get_deepseek_client()
    response = client1.chat.completions.create(
        model=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": str(user_input)},
        ],
        stream=False
    )
    return response.choices[0].message.content


def call_llm_qwen(system_prompt, user_input):
    client2 = _get_qwen_client()
    completion = client2.chat.completions.create(
        model="qwen3-next-80b-a3b-instruct",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        # Disable thinking mode for non-streaming Qwen3 inference
        extra_body={"enable_thinking": False}
    )
    return completion.choices[0].message.content


def get_data_from_txt(txt_path):
    with open(txt_path, 'r', encoding='utf-8') as f:
        data = f.read()
    return data


# Locate candidate API line/column positions and annotate each source line with its 1-based line number.
def locate_api_in_code(code, target_api):
    api_pattern_1 = rf"(?<=[_.?\':(]){re.escape(target_api)}(?![A-Za-z])"
    api_pattern_2 = rf"(?<![A-Za-z]){re.escape(target_api)}(?=[_.?:()])"
    api_pattern = f"({api_pattern_1}|{api_pattern_2})"
    matches = []
    lines = code.splitlines()
    if len(lines) < 100:
        code_num = len(lines)
    else:
        code_num = 0
    line_count = len(lines)
    num_width = len(str(line_count))
    numbered_lines = ""
    for line_num, line in enumerate(lines, start=1):
        for match in re.finditer(api_pattern, line):
            matched_text = match.group(0)
            if matched_text.strip('?.:\'_()') == target_api:  # Require exact token match rather than substring containment
                start_col = match.start() + 1  # Convert to 1-based column number
                end_col = match.end() + 1
                matches.append({
                    "line": line_num,
                    "start_col": start_col,
                    "end_col": end_col,
                })
        line = line.rstrip('\n\r')
        numbered_line = f"{line}  # {line_num:>{num_width}}"
        numbered_lines = numbered_lines + numbered_line + '\n'
    code_lines = []
    for match in matches:
        if len(lines) < 100:
            code_lines.append(code)
        else:
            code_lines.append(get_lines_around(numbered_lines, match.get("line"), before=10, after=100))
    return matches, code_lines, code_num, numbered_lines


def get_lines_around(code, n, before=5, after=100):
    lines = code.splitlines()
    start_line = max(0, n - 1 - before)  # n - 1 because list indexing is 0-based
    end_line = min(len(lines), n - 1 + after + 1)  # +1 because Python slice end is exclusive
    result_lines = lines[start_line:end_line]
    return '\n'.join(result_lines)


def API_name_filter(text):
    first_part = text.split('(', 1)[0]
    pre_first_part = first_part.split(':', 1)[0]
    result = pre_first_part.rsplit('.', 1)[-1].strip()
    return result


def step_API_search(start_level, end_level, directory_path, resource_path):
    allowed_extensions = {'.ets', '.ts', '.js', '.cpp', '.c', '.h', '.java', '.kt'}
    API_list = read_API_list(start_level, end_level, resource_path)
    API_file_list, num_codes = [], []
    for root, dirs, files in os.walk(directory_path):
        for file in tqdm(files):
            file_extension = os.path.splitext(file)[1].lower()
            if file_extension in allowed_extensions:
                file_path = os.path.join(root, file)
                try:
                    location_list1, location_list2 = API_location(file_path, 'utf-8', API_list)
                    API_file_list.extend(location_list1)
                    num_codes.extend(location_list2)
                except UnicodeDecodeError:
                    try:
                        location_list1, location_list2 = API_location(file_path, 'latin-1', API_list)
                        API_file_list.extend(location_list1)
                        num_codes.extend(location_list2)
                    except Exception:
                        print(f"Unable to decode file: {file_path}")
                except Exception as e:
                    print(f"Error reading file {file_path}: {str(e)}")
    return API_file_list, num_codes


def API_location(file_path, encoding, API_list):
    API_file_list = []
    num_codes = []
    with open(file_path, 'r', encoding=encoding) as f2:
        content = f2.read()
        for index, API in enumerate(API_list[0]):
            simple_API = API_name_filter(API)
            if check_simple_api_in_content(simple_API, content):
                location, num_code, code_len, all_code = locate_api_in_code(content, simple_API)
                if location:
                    API_file_list.append([str(API), str(file_path), API_list[1][index], location, code_len, all_code])
                    num_codes.append(num_code)
    return API_file_list, num_codes


def check_simple_api_in_content(simple_API, content):
    """Check whether simple_API appears at valid identifier boundaries in content."""
    pattern1 = rf"(?<=[_.?\':(]){re.escape(simple_API)}(?![A-Za-z])"
    pattern2 = rf"(?<![A-Za-z]){re.escape(simple_API)}(?=[_.?:()])"
    if not re.search(re.escape(simple_API), content):
        return False
    elif re.search(pattern1, content):
        return True
    elif re.search(pattern2, content):
        return True
    else:
        return False


def extract_code_blocks(text):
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


def get_line(location_information):
    line_str = ''
    for infor in location_information:
        line_str = line_str + str(infor['line']) + ', '
    line_str = line_str.rstrip(', ')
    return line_str


def step_code_search(API_file_list, new_code):
    API_code_list = [['API', 'code', 'file_path', 'API_level', 'API position', 'code lines', 'code_lstrip']]
    for id, item in enumerate(tqdm(API_file_list)):
        if item[4] != 0:
            new_prompt = f"""[Command-1] Read the supplied mobile application source code and determine whether it genuinely uses the SDK API: {item[0]}. Note that class names, method/function names, properties, enum types, and enum constants all qualify as APIs. The decision has two possible outcomes: "Used" or "Not Used".
            [Constraint-1] Decision criteria — classify as "Used" only if: (1) the code references the API identifier; and (2) when parameter signatures are specified, the argument types and arity in the code conform to the API signature. Otherwise classify as "Not Used".
            [IF the decision is "Not Used"]
                [Command-2] Output ONLY the exact string "Not Used"
            [ELSE]
                [Command-3] Output ONLY the exact string "Used"
            """
            match = call_llm(new_prompt, new_code[id])
            if match.strip() != 'Not Used':
                for location in tqdm(item[3]):
                    API_code_list.append([item[0], new_code[id], item[1], item[2], location, f"1-{item[4]}", -1])
        else:
            print(">100 lines: running bounded context extraction")
            prompt = """
[Command-1] Read the supplied mobile application source code, where the integer after `#` at the end of each line indicates its 1-based line number. Determine whether line {{line}} genuinely uses the SDK API: {{API}}. Note that class names, method/function names, properties, enum types, and enum constants all qualify as APIs. The decision has two possible outcomes: "Used" or "Not Used".
[Constraint-1] Decision criteria — classify as "Used" only if: (1) the code references the API identifier; and (2) when parameter signatures are specified, the argument types and arity in the code conform to the API signature. Otherwise classify as "Not Used".
[IF the decision is "Not Used"]
    [Command-2] Output ONLY the exact string "Not Used" and do not execute subsequent commands.
[ELSE]
    [Command-3] Extract line {{line}} together with its minimal affected code context — i.e., surrounding statements, control flow, variable definitions, and dependent logic that may require modification if this API changes. Preserve original indentation.
    [Command-4] Report the start and end line numbers of the extracted affected code context in the JSON format below wrapped in ```json:
    [OUTPUT]
        {
            "line": "start_line-end_line"
        }
    [END_OF_OUTPUT]
"""
            for loc_id, location in enumerate(tqdm(item[3])):
                print(f"API: {item[0]} — candidate search #{loc_id + 1}")
                replace_dict = {
                    '{{API}}': item[0],
                    '{{line}}': str(location.get("line"))
                }
                pattern = re.compile("|".join(map(re.escape, replace_dict.keys())))
                new_prompt = pattern.sub(lambda m: replace_dict[m.group(0)], prompt)
                match = call_llm(new_prompt, new_code[id][loc_id])
                if match.strip() != 'Not Used':
                    line_list = extract_code_blocks(match)
                    line_str = line_list['line']
                    lines = line_str.split('-')
                    start_line = int(lines[0])
                    end_line = int(lines[1])
                    dif = get_lineDef_num(int(location.get("line")), start_line)
                    code_str = get_lines_from_text(new_code[id][loc_id], dif, end_line - start_line + dif)
                    lstrip = get_code_lstrip(code_str)
                    clear_code = '\n'.join([line.split('#')[0] for line in code_str.splitlines()])
                    API_code_list.append([item[0], clear_code, item[1], item[2], location, line_str, lstrip])
    return API_code_list


def get_lineDef_num(API_line, start_line):
    if API_line < 11:
        code_line = 1
    else:
        code_line = API_line - 10
    dif = start_line - code_line + 1
    return dif


def get_lines_from_text(text, start, end):
    lines = text.splitlines(keepends=True)
    if start < 1 or end < start or start > len(lines):
        return ""
    end = min(end, len(lines))
    selected_lines = lines[start - 1:end]
    return ''.join(selected_lines)


def get_code_lstrip(code, ignore_comments=True, tab_width=4):
    lines = code.split('\n')
    min_indent = len(lines[0]) - len(lines[0].lstrip())
    for _line_num, line in enumerate(lines, 1):
        if not line.strip():
            continue
        if ignore_comments and line.lstrip().startswith('#'):
            continue
        line = line.replace('\t', ' ' * tab_width)
        indent = len(line) - len(line.lstrip())
        if indent < min_indent:
            min_indent = indent
        return min_indent


def get_data_from_json(json_path):
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return data


# Stage 1: API search, identity verification, and affected context extraction
def run(start_level, end_level, directory_path, resource_path, output_csv=None):
    API_file_list, number_code = step_API_search(start_level, end_level, directory_path, resource_path)
    API_code_list = step_code_search(API_file_list, number_code)
    df = pd.DataFrame(API_code_list[1:], columns=API_code_list[0])
    if output_csv is None:
        output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'output')
        output_csv = os.path.join(output_dir, 'position.csv')
    os.makedirs(os.path.dirname(os.path.abspath(output_csv)), exist_ok=True)
    df.to_csv(output_csv, index=False, encoding='utf-8')
    print(f"API localization results saved to: {output_csv}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Stage 1: Candidate API localization and LLM semantic context extraction.")
    parser.add_argument("--start-level", type=int, default=11, help="Source mobile OS SDK API level (default: 11)")
    parser.add_argument("--end-level", type=int, default=20, help="Target mobile OS SDK API level (default: 20)")
    parser.add_argument(
        "--input-dir",
        default=str(PROJECT_ROOT / "data" / "example"),
        help="Directory containing target mobile application source files",
    )
    parser.add_argument(
        "--resource-dir",
        default=str(PROJECT_ROOT / "data" / "knowledge base"),
        help="Path to the API change knowledge base directory",
    )
    parser.add_argument(
        "--output-csv",
        default=str(Path(__file__).resolve().parent / "output" / "position.csv"),
        help="Output CSV path for localized API positions",
    )
    args = parser.parse_args()
    run(args.start_level, args.end_level, args.input_dir, args.resource_dir, args.output_csv)
