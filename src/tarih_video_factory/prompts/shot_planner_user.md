# Channel

- Name: {{ channel.channel.name }}
- Language: {{ channel.channel.language }}
- Content type: {{ channel.channel.content_type }}
- Delivery: {{ channel.video.delivery_width }}x{{ channel.video.delivery_height }},
  {{ channel.video.aspect_ratio }}, {{ channel.video.default_fps }} fps
- Visual style: {{ channel.visual_style.description | trim }}
- Contrast: {{ channel.visual_style.contrast }}
- At most {{ channel.visual_style.max_primary_focal_elements }} primary focal elements per frame
- Modern objects allowed: {{ channel.visual_style.modern_objects_allowed }}
- Modern flags allowed: {{ channel.visual_style.modern_flags_allowed }}
- Modern borders allowed: {{ channel.visual_style.modern_borders_allowed }}
- Text inside ordinary scene images allowed: {{ channel.visual_style.accidental_text_allowed }}
- Period-appropriate clothing required: {{ channel.historical_rules.use_period_appropriate_clothing }}
- Character age must match the scene date: {{ channel.historical_rules.preserve_character_age_by_date }}
- Document text must never be invented: {{ channel.historical_rules.do_not_invent_document_text }}
- Archive search permitted: {{ channel.planning.allow_archive_search }}
- Map rendering permitted: {{ channel.planning.allow_map_render }}
- Reuse with crop permitted: {{ channel.planning.allow_reuse_with_crop }}
- AI video permitted: {{ channel.planning.allow_ai_video }}

# Character registry

{% if characters.characters %}
{% for character in characters.characters -%}
- `{{ character.id }}` — {{ character.display_name }}
  {%- if character.birth_year %} (b. {{ character.birth_year }}{% if character.death_year %}, d. {{ character.death_year }}{% endif %}){% endif %}
  {%- if character.variants %}
  variants: {% for variant in character.variants %}{{ variant.id }} [{{ variant.valid_from_year }}–{{ variant.valid_to_year }}]{% if not loop.last %}, {% endif %}{% endfor %}
  {%- endif %}
{% endfor %}
{%- else %}
(no characters registered)
{%- endif %}

# Script segments

Offsets are character positions in the script text below. Use them exactly.

{% for segment in segments -%}
- `{{ segment.id }}` [{{ segment.char_start }}–{{ segment.char_end }}] {{ segment.kind }}: {{ segment.text }}
{% endfor %}

# Script text

The narratable range is {{ narratable_start }}–{{ narratable_end }}.

```
{{ script_text }}
```

# Task

Produce the shot plan for this script, following every rule in the system instructions.
