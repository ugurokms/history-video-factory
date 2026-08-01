{#-
  Canonical image prompt template.

  Rendered deterministically by PromptCompilationService from the shot and the channel
  configuration. Prompt text is English for image-model quality, but Turkish proper nouns,
  dates and any explicitly requested on-screen Turkish text are preserved verbatim.

  This file is the single place prompt wording lives — services must not build prompt strings
  in code.
-#}
{{ purpose_sentence }}: {{ setting }}, {{ period_year_label }}.

Style: {{ style_description }} Contrast: {{ contrast }}.
{%- if texture %} Surface: {{ texture }}.{% endif %}
{%- if shadow_palette %} Shadows in {{ shadow_palette }}.{% endif %}
{%- if highlight_palette %} Highlights in {{ highlight_palette }}.{% endif %}

Composition: {{ composition_framing }}; at most {{ primary_focal_elements }} primary focal
element{{ 's' if primary_focal_elements != 1 else '' }};
{%- if composition_depth %} {{ composition_depth }};{% endif %}
 keep subjects inside a {{ edge_safe_margin_percent }}% edge-safe margin
{%- if clear_silhouettes %}; clear, readable silhouettes{% endif %}
{%- if avoid_crowded_compositions %}; uncluttered arrangement{% endif %}
{%- if face_readability_priority %}; faces must remain legible{% endif %}
{%- if mobile_readability %}; the frame must read clearly on a small mobile screen{% endif %}.

Camera: {{ camera_shot_size }}, {{ camera_angle }}
{%- if camera_lens %}, {{ camera_lens }} lens{% endif %}
{%- if camera_depth_of_field %}, {{ camera_depth_of_field }}{% endif %}.

Lighting: {{ lighting_key }}; {{ lighting_mood }} mood
{%- if lighting_time_of_day %}; {{ lighting_time_of_day }}{% endif %}.

{% if subjects -%}
Subjects: {{ subjects }}
{% endif -%}
{% if historical_constraints -%}
Historical accuracy: {{ historical_constraints }}.
{% endif -%}
{% if on_screen_text -%}
On-screen text, rendered exactly as written and in Turkish: “{{ on_screen_text }}”.
{% endif -%}
