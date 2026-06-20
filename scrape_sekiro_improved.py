"""
Improved Sekiro Wiki Scraper - V2
Properly handles Sekiro-specific templates:
- {{ItemDescription|description text|ImageName}} (positional)
- {{Infobox_Boss|title=...|hp=...|...}} (key-value)
- {{ItemLocationTable|Area_LootList=...|...}} (location data)
"""
import requests
import time
import os
import re
import json
from pathlib import Path

BASE_URL = "https://sekiro-shadows-die-twice.fandom.com/api.php"
OUTPUT_DIR = Path(os.path.dirname(os.path.abspath(__file__)))

# Category classification
CATEGORY_MAP = {
    "Bosses": ["Bosses", "Boss"],
    "Mini_Bosses": ["Mini-Bosses", "Mini Bosses", "Mini-bosses"],
    "NPCs": ["NPCs", "NPC", "Characters", "Merchants"],
    "Items": ["Items", "Quick Items", "Key Items", "Consumables", "Materials", "Upgrade Materials", "Remnants"],
    "Prosthetic_Tools": ["Prosthetic Tools", "Prosthetic Attachments", "Prosthetic Tool Upgrades"],
    "Combat_Arts": ["Combat Arts", "Martial Arts"],
    "Skills": ["Skills", "Skill Trees", "Latent Skills"],
    "Enemies": ["Enemies", "Enemy"],
    "Locations": ["Locations", "Location", "Areas"],
    "Lore": ["Lore", "Endings", "Dragon's Heritage"],
    "Walkthrough": ["Walkthrough", "Walkthroughs", "Guides"],
}


def get_all_pages():
    """Fetch all page titles using allpages API."""
    pages = []
    apcontinue = None

    while True:
        params = {
            "action": "query",
            "list": "allpages",
            "aplimit": "500",
            "format": "json",
        }
        if apcontinue:
            params["apcontinue"] = apcontinue

        resp = requests.get(BASE_URL, params=params)
        data = resp.json()

        for page in data["query"]["allpages"]:
            pages.append({"title": page["title"], "pageid": page["pageid"]})

        if "continue" in data:
            apcontinue = data["continue"]["apcontinue"]
        else:
            break

        time.sleep(0.5)

    return pages


def fetch_page_batch(titles):
    """Fetch page content and categories for a batch of titles (max 50)."""
    params = {
        "action": "query",
        "titles": "|".join(titles),
        "prop": "revisions|categories",
        "rvprop": "content",
        "rvslots": "main",
        "cllimit": "500",
        "format": "json",
    }

    resp = requests.get(BASE_URL, params=params)
    data = resp.json()

    results = {}
    if "query" in data and "pages" in data["query"]:
        for pageid, page_data in data["query"]["pages"].items():
            if int(pageid) < 0:
                continue
            title = page_data.get("title", "")
            content = ""
            if "revisions" in page_data:
                rev = page_data["revisions"][0]
                if "slots" in rev and "main" in rev["slots"]:
                    content = rev["slots"]["main"].get("*", "")
                elif "*" in rev:
                    content = rev["*"]

            categories = []
            if "categories" in page_data:
                for cat in page_data["categories"]:
                    cat_title = cat["title"].replace("Category:", "")
                    categories.append(cat_title)

            results[title] = {
                "content": content,
                "categories": categories,
            }

    return results


def split_template_params(content):
    """Split template content on | while respecting nested {{}} and [[]]."""
    params = []
    current = []
    brace_depth = 0
    bracket_depth = 0

    for char in content:
        if char == '{':
            brace_depth += 1
            current.append(char)
        elif char == '}':
            brace_depth -= 1
            current.append(char)
        elif char == '[':
            bracket_depth += 1
            current.append(char)
        elif char == ']':
            bracket_depth -= 1
            current.append(char)
        elif char == '|' and brace_depth == 0 and bracket_depth == 0:
            params.append(''.join(current))
            current = []
        else:
            current.append(char)

    if current:
        params.append(''.join(current))

    return params


def find_template(wikitext, template_name):
    """Find a specific template in wikitext, return its full content between {{ and }}."""
    # Search case-insensitive for the template name
    pattern = r'\{\{' + re.escape(template_name)
    matches = list(re.finditer(pattern, wikitext, re.IGNORECASE))

    if not matches:
        return None

    start = matches[0].start()

    # Find matching }}
    depth = 0
    i = start
    while i < len(wikitext) - 1:
        if wikitext[i:i+2] == '{{':
            depth += 1
            i += 2
        elif wikitext[i:i+2] == '}}':
            depth -= 1
            i += 2
            if depth == 0:
                return wikitext[start+2:i-2]
        else:
            i += 1

    return None


def find_all_templates(wikitext):
    """Find all top-level templates, returning list of (name, full_content)."""
    templates = []
    i = 0
    while i < len(wikitext) - 1:
        if wikitext[i:i+2] == '{{':
            depth = 0
            start = i
            j = i
            while j < len(wikitext) - 1:
                if wikitext[j:j+2] == '{{':
                    depth += 1
                    j += 2
                elif wikitext[j:j+2] == '}}':
                    depth -= 1
                    j += 2
                    if depth == 0:
                        inner = wikitext[start+2:j-2]
                        # Get template name (first part before |)
                        parts = split_template_params(inner)
                        if parts:
                            name = parts[0].strip()
                            templates.append((name, inner))
                        break
                else:
                    j += 1
            i = j if j > i else i + 1
        else:
            i += 1
    return templates


def extract_item_description(wikitext):
    """Extract ItemDescription template content (positional params)."""
    content = find_template(wikitext, "ItemDescription")
    if not content:
        return None

    parts = split_template_params(content)
    if len(parts) < 2:
        return None

    # parts[0] = "ItemDescription", parts[1] = description text, parts[2] = image name (optional)
    desc_text = parts[1].strip()

    # Clean HTML from description
    desc_text = re.sub(r'<br\s*/?>', '\n', desc_text)
    desc_text = re.sub(r'<[^>]+>', '', desc_text)
    # Clean wiki links
    desc_text = re.sub(r'\[\[[^\]]*\|([^\]]*)\]\]', r'\1', desc_text)
    desc_text = re.sub(r'\[\[([^\]]*)\]\]', r'\1', desc_text)
    # Clean templates
    desc_text = re.sub(r'\{\{[^{}]*\}\}', '', desc_text)
    desc_text = desc_text.strip()

    return desc_text


def extract_infobox_params(wikitext):
    """Extract parameters from any Infobox-style template."""
    templates = find_all_templates(wikitext)

    for name, content in templates:
        name_lower = name.lower().replace('_', ' ')
        if 'infobox' in name_lower or name_lower in ['boss', 'character', 'enemy', 'npc']:
            parts = split_template_params(content)
            params = {}
            for part in parts[1:]:  # Skip template name
                part = part.strip()
                if '=' in part:
                    key, _, value = part.partition('=')
                    key = key.strip().lower()
                    value = value.strip()
                    # Clean value
                    value = clean_wiki_value(value)
                    if value and value not in ('-', 'N/A', 'n/a', ''):
                        params[key] = value
            if params:
                return name, params

    return None, {}


def extract_location_table(wikitext):
    """Extract ItemLocationTable data."""
    content = find_template(wikitext, "ItemLocationTable")
    if not content:
        return {}

    parts = split_template_params(content)
    locations = {}

    for part in parts[1:]:  # Skip template name
        part = part.strip()
        if '=' in part:
            key, _, value = part.partition('=')
            key = key.strip()
            value = value.strip()

            # Clean the key name
            display_key = key.replace('_LootList', '').replace('_lootlist', '')
            display_key = display_key.replace('_', ' ').strip()

            if value and display_key:
                # Clean wiki markup from location entries
                value = re.sub(r'\[\[[^\]]*\|([^\]]*)\]\]', r'\1', value)
                value = re.sub(r'\[\[([^\]]*)\]\]', r'\1', value)
                value = re.sub(r'\{\{[Ss]en\|(\d+)\}\}', r'\1 Sen', value)
                value = re.sub(r'\{\{[^{}]*\}\}', '', value)
                value = value.strip()
                if value:
                    locations[display_key] = value

    return locations


def clean_wiki_value(value):
    """Clean wiki markup from a parameter value."""
    value = re.sub(r'\[\[(File|Image):[^\]]*\]\]', '', value)
    value = re.sub(r'\[\[[^\]]*\|([^\]]*)\]\]', r'\1', value)
    value = re.sub(r'\[\[([^\]]*)\]\]', r'\1', value)
    value = re.sub(r'<br\s*/?>', ' ', value)
    value = re.sub(r'<[^>]+>', '', value)
    value = re.sub(r'\{\{[Ii]con\|([^}]*)\}\}', r'\1', value)
    value = re.sub(r'\{\{[Ss]en\|(\d+)\}\}', r'\1 Sen', value)
    value = re.sub(r'\{\{SpiritEmblems?\|(\d+)[^}]*\}\}', r'\1 Spirit Emblems', value)
    value = re.sub(r'\{\{[^|{}]*\|([^{}]*)\}\}', r'\1', value)
    value = re.sub(r'\{\{[^{}]*\}\}', '', value)
    value = re.sub(r'\s+', ' ', value).strip()
    return value


def classify_page(title, categories):
    """Classify a page into a directory based on its categories."""
    cats_lower = [c.lower() for c in categories]

    for dir_name, keywords in CATEGORY_MAP.items():
        for keyword in keywords:
            if keyword.lower() in cats_lower:
                return dir_name

    title_lower = title.lower()
    if any(word in title_lower for word in ["walkthrough", "guide"]):
        return "Walkthrough"

    return "Misc"


def is_redirect(content):
    """Check if page is a redirect."""
    return content.strip().lower().startswith('#redirect')


def wikitext_to_markdown_body(wikitext):
    """Convert wikitext body to markdown, skipping template blocks."""
    # Remove known template blocks entirely (they're handled separately)
    # Remove {{ItemDescription|...}}
    wikitext = remove_template_block(wikitext, "ItemDescription")
    # Remove {{ItemLocationTable|...}}
    wikitext = remove_template_block(wikitext, "ItemLocationTable")
    # Remove {{ItemUseGif}}
    wikitext = remove_template_block(wikitext, "ItemUseGif")
    # Remove nav templates
    wikitext = remove_template_block(wikitext, "ProstheticToolsNav")
    wikitext = remove_template_block(wikitext, "CombatArtsNav")
    wikitext = remove_template_block(wikitext, "SkillsNav")
    # Remove Gallery templates (processed separately if needed)
    wikitext = remove_template_block(wikitext, "Gallery")
    # Remove infobox templates
    for tname in ["Infobox_Boss", "Infobox Boss", "Infobox_Character", "Infobox_Enemy",
                  "Infobox_NPC", "Infobox_Location", "Infobox", "Boss Infobox",
                  "Character Infobox", "Enemy Infobox"]:
        wikitext = remove_template_block(wikitext, tname)

    lines = wikitext.split('\n')
    output_lines = []

    for line in lines:
        stripped = line.strip()

        # Skip empty template lines
        if stripped.startswith('{{') and stripped.endswith('}}'):
            continue

        # Skip NOTOC, categories, interwiki
        if stripped.startswith('__') and stripped.endswith('__'):
            continue
        if re.match(r'\[\[Category:', stripped):
            continue
        if re.match(r'\[\[[a-z]{2}:', stripped):
            continue
        # Skip <noinclude> tags
        if stripped in ('<noinclude>', '</noinclude>'):
            continue

        # Convert headers
        line = re.sub(r'^={5}\s*(.+?)\s*={5}', r'##### \1', line)
        line = re.sub(r'^={4}\s*(.+?)\s*={4}', r'#### \1', line)
        line = re.sub(r'^={3}\s*(.+?)\s*={3}', r'### \1', line)
        line = re.sub(r'^={2}\s*(.+?)\s*={2}', r'## \1', line)

        # Convert bold/italic
        line = re.sub(r"'''(.+?)'''", r'**\1**', line)
        line = re.sub(r"''(.+?)''", r'*\1*', line)

        # Convert links
        line = re.sub(r'\[\[(File|Image):[^\]]*\]\]', '', line)
        line = re.sub(r'\[\[[^\]]*\|([^\]]*)\]\]', r'\1', line)
        line = re.sub(r'\[\[([^\]]*)\]\]', r'\1', line)

        # Convert bullet points
        line = re.sub(r'^\*\*\*\s*', '      - ', line)
        line = re.sub(r'^\*\*\s*', '    - ', line)
        line = re.sub(r'^\*\s*', '- ', line)

        # Convert numbered lists
        if re.match(r'^#+\s', line):
            hashes = len(re.match(r'^(#+)', line).group(1))
            indent = '   ' * (hashes - 1)
            line = re.sub(r'^#+\s*', f'{indent}1. ', line)

        # Clean inline templates
        line = re.sub(r'\{\{[Ss]en\|(\d+)\}\}', r'\1 Sen', line)
        line = re.sub(r'\{\{SpiritEmblems?\|(\d+)[^}]*\}\}', r'\1 Spirit Emblems', line)
        line = re.sub(r'\{\{PerilousAttack\|([^}]*)\}\}', r'**\1**', line)
        line = re.sub(r'\{\{PAGENAME\}\}', '', line)

        # Remove ref tags
        line = re.sub(r'<ref[^>]*>.*?</ref>', '', line)
        line = re.sub(r'<ref[^>]*/>', '', line)
        # Remove remaining HTML
        line = re.sub(r'<hr\s*/?>', '---', line)
        line = re.sub(r'<[^>]+>', '', line)

        # Remove remaining simple templates
        line = re.sub(r'\{\{[^{}]*\}\}', '', line)

        output_lines.append(line)

    text = '\n'.join(output_lines)
    # Clean up multiple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Remove wiki tables (simple removal - they're formatting artifacts mostly)
    text = re.sub(r'\{\|[^}]*\|\}', '', text, flags=re.DOTALL)
    return text.strip()


def remove_template_block(wikitext, template_name):
    """Remove a specific template block from wikitext."""
    pattern = r'\{\{' + re.escape(template_name)
    match = re.search(pattern, wikitext, re.IGNORECASE)
    if not match:
        return wikitext

    start = match.start()
    depth = 0
    i = start
    while i < len(wikitext) - 1:
        if wikitext[i:i+2] == '{{':
            depth += 1
            i += 2
        elif wikitext[i:i+2] == '}}':
            depth -= 1
            i += 2
            if depth == 0:
                # Remove this block
                return wikitext[:start] + wikitext[i:]
        else:
            i += 1

    return wikitext


def improved_wikitext_to_markdown(title, wikitext, categories):
    """Convert wikitext to markdown with proper template parameter extraction."""
    if is_redirect(wikitext):
        target = re.sub(r'#[Rr][Ee][Dd][Ii][Rr][Ee][Cc][Tt]\s*\[\[([^\]]+)\]\].*', r'\1', wikitext.strip())
        return f"# {title}\n\n*Redirects to: [{target}]({target})*\n"

    # Extract all structured data
    item_description = extract_item_description(wikitext)
    infobox_name, infobox_params = extract_infobox_params(wikitext)
    locations = extract_location_table(wikitext)

    # Build markdown
    parts = []

    # Title
    parts.append(f"# {title}")
    parts.append("")

    # Categories
    if categories:
        parts.append(f"**Categories:** {', '.join(categories)}")
        parts.append("")

    parts.append("---")
    parts.append("")

    # In-game description (the most critical missing data!)
    if item_description:
        parts.append("## In-Game Description")
        parts.append("")
        parts.append(f"> {item_description}")
        parts.append("")

    # Infobox parameters table
    if infobox_params:
        # Filter out image/display params
        skip_keys = {"image", "image1", "image2", "imagewidth", "caption", "icon",
                     "width", "float", "style", "unnamed 1"}
        display_params = {k: v for k, v in infobox_params.items() if k not in skip_keys}

        if display_params:
            parts.append("## Details")
            parts.append("")
            parts.append("| Property | Value |")
            parts.append("|----------|-------|")
            for key, value in display_params.items():
                display_key = key.replace("_", " ").title()
                # Truncate very long values in table
                display_val = value if len(value) <= 150 else value[:147] + "..."
                parts.append(f"| **{display_key}** | {display_val} |")
            parts.append("")

    # Location data
    if locations:
        parts.append("## Availability / Locations")
        parts.append("")
        for area, items in locations.items():
            parts.append(f"### {area}")
            parts.append("")
            # Items are usually bullet points
            for line in items.split('\n'):
                line = line.strip()
                if line:
                    if not line.startswith('-') and not line.startswith('*'):
                        parts.append(f"- {line}")
                    else:
                        line = re.sub(r'^\*\s*', '- ', line)
                        parts.append(line)
            parts.append("")

    # Body content
    body = wikitext_to_markdown_body(wikitext)
    if body:
        # If we already have sections above, add a separator
        if item_description or infobox_params or locations:
            parts.append("## Content")
            parts.append("")
        parts.append(body)

    result = '\n'.join(parts)
    # Final cleanup of excessive blank lines
    result = re.sub(r'\n{3,}', '\n\n', result)
    return result


def safe_filename(title):
    """Convert title to safe filename."""
    name = title.replace('/', '_').replace('\\', '_')
    name = re.sub(r'[<>:"|?*]', '', name)
    return name + ".md"


def main():
    print("=" * 60)
    print("Sekiro Wiki Improved Scraper V2")
    print("Fixing ItemDescription + Infobox + Location extraction")
    print("=" * 60)

    # Step 1: Get all pages
    print("\n[1/4] Fetching all page titles...")
    all_pages = get_all_pages()
    print(f"  Found {len(all_pages)} pages total")

    # Step 2: Fetch content in batches
    print("\n[2/4] Fetching page content in batches of 50...")
    page_data = {}
    titles = [p["title"] for p in all_pages]

    batch_size = 50
    for i in range(0, len(titles), batch_size):
        batch = titles[i:i+batch_size]
        batch_results = fetch_page_batch(batch)
        page_data.update(batch_results)

        fetched = min(i + batch_size, len(titles))
        if fetched % 200 == 0 or fetched == len(titles):
            print(f"  Fetched {fetched}/{len(titles)} pages...")

        time.sleep(0.5)

    print(f"  Total pages fetched: {len(page_data)}")

    # Step 3: Process and write files
    print("\n[3/4] Processing pages and writing markdown files...")

    for dir_name in list(CATEGORY_MAP.keys()) + ["Misc"]:
        dir_path = OUTPUT_DIR / dir_name
        dir_path.mkdir(exist_ok=True)

    stats = {
        "total": 0,
        "redirects": 0,
        "with_description": 0,
        "with_infobox": 0,
        "with_locations": 0,
        "minimal": 0,
        "dirs": {},
    }

    sample_descriptions = []

    for title, data in page_data.items():
        content = data["content"]
        categories = data["categories"]

        if not content:
            continue

        stats["total"] += 1

        if is_redirect(content):
            stats["redirects"] += 1
            continue

        # Classify page
        dir_name = classify_page(title, categories)

        # Convert to markdown
        markdown = improved_wikitext_to_markdown(title, content, categories)

        # Track stats
        desc = extract_item_description(content)
        if desc:
            stats["with_description"] += 1
            if len(sample_descriptions) < 5:
                sample_descriptions.append((title, dir_name, desc[:200]))

        _, infobox = extract_infobox_params(content)
        if infobox:
            stats["with_infobox"] += 1

        locs = extract_location_table(content)
        if locs:
            stats["with_locations"] += 1

        if len(markdown) < 100:
            stats["minimal"] += 1

        # Write file
        dir_path = OUTPUT_DIR / dir_name
        dir_path.mkdir(exist_ok=True)
        filename = safe_filename(title)
        filepath = dir_path / filename

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(markdown)

        stats["dirs"][dir_name] = stats["dirs"].get(dir_name, 0) + 1

    # Step 4: Write README
    print("\n[4/4] Writing README.md...")

    readme_parts = [
        "# Sekiro: Shadows Die Twice - Wiki Document",
        "",
        "A structured collection of wiki content for Sekiro: Shadows Die Twice.",
        "",
        f"**Total Pages:** {stats['total']}",
        f"**Redirects:** {stats['redirects']}",
        f"**Pages with in-game descriptions:** {stats['with_description']}",
        f"**Pages with infobox data:** {stats['with_infobox']}",
        f"**Pages with location data:** {stats['with_locations']}",
        f"**Pages with minimal content (<100 chars):** {stats['minimal']}",
        "",
        "## Directory Structure",
        "",
    ]

    for dir_name in sorted(stats["dirs"].keys()):
        count = stats["dirs"][dir_name]
        readme_parts.append(f"- **{dir_name}/** - {count} pages")

    readme_parts.extend([
        "",
        "## Sources",
        "",
        "- [Sekiro Fandom Wiki](https://sekiro-shadows-die-twice.fandom.com/)",
        "",
        "## Notes",
        "",
        "- Content scraped and converted from MediaWiki format to Markdown",
        "- In-game descriptions extracted from {{ItemDescription}} templates",
        "- Infobox parameters extracted into structured tables",
        "- Location/availability data parsed from {{ItemLocationTable}} templates",
        "- Nested templates handled correctly during parameter splitting",
        "- Some pages may have minimal content if the wiki page itself is sparse",
        "",
    ])

    readme_path = OUTPUT_DIR / "README.md"
    with open(readme_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(readme_parts))

    # Print results
    print("\n" + "=" * 60)
    print("RESULTS")
    print("=" * 60)
    print(f"Total pages processed: {stats['total']}")
    print(f"Redirects (skipped): {stats['redirects']}")
    print(f"Pages WITH in-game description: {stats['with_description']}")
    print(f"Pages with infobox params: {stats['with_infobox']}")
    print(f"Pages with location data: {stats['with_locations']}")
    print(f"Minimal content pages: {stats['minimal']}")
    print(f"\nDirectory breakdown:")
    for dir_name in sorted(stats["dirs"].keys()):
        print(f"  {dir_name}: {stats['dirs'][dir_name]} pages")

    print(f"\n{'=' * 60}")
    print("SAMPLE PAGES WITH IN-GAME DESCRIPTIONS (the key fix!)")
    print("=" * 60)
    for title, dir_name, desc in sample_descriptions:
        print(f"\n--- {title} ({dir_name}) ---")
        print(f"  Description: {desc}")

    print(f"\nDone! Files written to: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
