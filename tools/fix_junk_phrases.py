import re

with open('scraper/venue_list.py', 'r') as f:
    content = f.read()

# Remove the problematic junk phrases from the list
pattern = r'(        "venue app",)\s+"alternative indie",\s+"hard rock metal",\s+"country folk",\s+"pop rock",\s+"r&b jazz",\s+"september",\s+"november",\s+"december",\s+"february",\s+"exhibitions",\s+"entertainment",\s+"conferences",\s+"classical",'
replacement = r'\1'
content = re.sub(pattern, replacement, content)

with open('scraper/venue_list.py', 'w') as f:
    f.write(content)

print('Fixed venue_list.py - removed problematic month and genre names from junk phrases')
