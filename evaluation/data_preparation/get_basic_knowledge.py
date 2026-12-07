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
            print(f"LLM JSON parsing error: {e}")
            print(content)
            return {}


def get_available_divs(page, url_now):
    # Extract all div elements with class == tiledSection
    tiledSections = page.eval_on_selector_all(
        "div.tiledSection",
        "elements => elements.map(el => el.outerHTML)"
    )
    prompt = """
[Persona] You are a web change-log extractor. Extract the required structured attributes from the supplied HTML div source. [END_OF_Persona]
[Audience] The input HTML div describes an SDK API or component change entry in an official mobile OS release log. [END_OF_Audience]
[Instruction: Basic Knowledge Extraction]
    [COMMAND-1] Remove HTML tags and retain valid textual content from the div source.
    [IF the textual content contains only a library/kit name]
        [COMMAND-2] Output the library/kit name in the JSON format below wrapped in Markdown:
        [OUTPUT FOR COMMAND-2]
            {
                "kit": "<library or kit name>"
            }
        [END_OF_OUTPUT]
    [ELSE]
        [COMMAND-3] Determine whether the entry describes a concrete SDK API change that may require application code adaptation. Treat the entry as NOT API-related if any of the following holds: (1) it explicitly states that no application adaptation is required; (2) it mentions only a UI component without any concrete API signature; (3) it explicitly states "Not applicable" or "No API involved"; or (4) it refers only to an unspecified broad category of APIs without naming a specific API.
        [IF NOT API-related]
            [COMMAND-4] Output "Not API-related" in the JSON format below wrapped in Markdown, and skip COMMAND-5:
            [OUTPUT FOR COMMAND-4]
                {
                    "title": "Not API-related"
                }
            [END_OF_OUTPUT]
        [ELSE]
            [COMMAND-5] Extract seven attributes from the entry: change summary (title), change reason, adaptation guidance (advice), changed API signature(s), behavior before the change, behavior after the change, and starting API level. Wrap the JSON output in Markdown:
            [OUTPUT FOR COMMAND-5]
                {
                    "title": "Change summary (typically the heading sentence of the entry)",
                    "reason": "Change reason stated in the entry",
                    "advice": "Adaptation guidance including any illustrative code snippets",
                    "API information": [
                        {
                            "API": "Changed API signature (strip prose annotations, include parameter list, and prepend class name as ClassName.methodName(params) when applicable)",
                            "before": "Behavior before the change",
                            "after": "Behavior after the change",
                            "API level": "Applicable starting SDK API level"
                        }
                    ]
                }
            [END_OF_OUTPUT]
[END_OF_Instruction]
"""
    kit = ''
    entity_list = []
    for tiledSection in tiledSections:
        if "does not involve application adaptation" in tiledSection.lower():
            continue
        entity_json = call_llm(prompt, tiledSection)
        entities = extract_json_blocks(entity_json)
        if entities.get('kit'):
            kit = entities['kit']
            print(f"Current kit switched to: {kit}")
        elif entities.get('title') and entities.get('title') != "Not API-related":
            entities['kit'] = kit
            entities['url'] = url_now + "#" + entities.get('title')
            entity_list.append(entities)
    return entity_list


def extract_api_changes_with_playwright(url):
    """Extract official mobile OS SDK API change entries using Playwright."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        print(f"Visiting: {url}")
        page.goto(url, wait_until="networkidle", timeout=30000)
        target_entities = get_available_divs(page, url)
        return target_entities


def save_to_json(API_level, data, output_dir):
    """Persist extracted API change entries to a JSON file."""
    try:
        information_dir = os.path.join(output_dir, "information")
        os.makedirs(information_dir, exist_ok=True)
        output_file = os.path.join(information_dir, f"api{API_level}.json")
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"Saved extracted data to: {output_file}")
        print(f"Total extracted API change entries: {len(data)}")
        return output_file
    except Exception as e:
        print(f"Failed to save JSON file: {e}")
        return None


def main(version):
    """Crawl and extract API change entries for a specified SDK release."""
    api_changes = []
    for url in version.get('url'):
        if version.get('API_level') == 12:
            url1 = "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-targeting-api12-" + url
            api_changes.extend(extract_api_changes_with_playwright(url1))
        url2 = "https://developer.huawei.com/consumer/cn/doc/harmonyos-releases/changelogs-for-all-apps-" + url
        print("Extracting official SDK API changelog entries...")
        api_changes.extend(extract_api_changes_with_playwright(url2))

        if not api_changes:
            print("No API change entries extracted.")
            return
        data_dir = str(PROJECT_ROOT / "data")
        save_to_json(version.get('API_level'), api_changes, data_dir)


if __name__ == "__main__":
    urls = [
        {'API_level': 12, 'url': ['b071', "b065", "b060", "b035", "b031"]},
        {'API_level': 13, 'url': ["b112", "b106"]},
        {'API_level': 14, 'url': ["b123sp16"]},
        {'API_level': 15, 'url': ["5033", "5032", "5031"]},
        {'API_level': 18, 'url': ['5101']},
        {'API_level': 20, 'url': ['6001', '6002', '6003', '6004']},
    ]
    test_urls = {
        'API_level': 12,
        'url': ['b071', "b065", "b060", "b035", "b031"]
    }
    main(test_urls)
