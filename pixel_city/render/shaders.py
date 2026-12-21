"""GLSL 3.30. Surfaces are shaded on a world-space texel grid, which is what makes 3D read as pixel art."""

COMMON = """
#version 330
uniform mat4 view_proj;
uniform vec3 eye;
uniform float time;
uniform vec3 pal[64];
uniform vec2 wind;          // direction * strength
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
float hash(vec3 p) { p = fract(p * .1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y) * p.z); }
float noise(vec2 p) { vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y); }
const vec3 NORMAL[6] = vec3[](vec3(1,0,0), vec3(-1,0,0), vec3(0,1,0), vec3(0,-1,0), vec3(0,0,1), vec3(0,0,-1));
"""

LIGHT = """
uniform sampler2DShadow shadow_map;
uniform mat4 light_proj;
uniform vec3 light_dir, light_colour, sky_light, bounce_light, horizon;
uniform float haze, snow, wetness, flash;
const float TEXEL = 8.;
vec3 snap(vec3 p) { return (floor(p * TEXEL + .001) + .5) / TEXEL; }
float cloud_shade(vec3 p);
float shadow(vec3 p, vec3 n) {
  vec4 q = light_proj * vec4(p + n * .10 + light_dir * .05, 1);
  vec3 s = q.xyz * .5 + .5;
  if (any(lessThan(s, vec3(0))) || any(greaterThan(s, vec3(1)))) return 1.;
  return max(texture(shadow_map, s), smoothstep(.85, 1., max(abs(q.x), abs(q.y))));
}
vec3 shade(vec3 albedo, vec3 p, vec3 n, float ao, float through) {
  float d = mix(max(dot(n, light_dir), 0.), .55, through);      // leaves glow a little
  vec3 ambient = mix(bounce_light, sky_light, n.y * .5 + .5) * (n.x != 0. ? .92 : 1.);
  return albedo * (light_colour * d * shadow(p, n) * cloud_shade(p) + (ambient + flash * vec3(.8, .9, 1.3)) * ao);
}
vec3 air(vec3 c, vec3 p) { return mix(c, horizon, 1. - exp(-pow(distance(p, eye) * haze, 1.6))); }
uniform vec2 drift; uniform float cover;
float cloud_shade(vec3 p) {            // soft pixelated patches gliding over the land
  float n = noise((p.xz - drift) * .045) * .65 + noise((p.xz - drift) * .11 + 7.) * .35;
  return 1. - .42 * smoothstep(.0, .05, n - mix(.74, .52, cover)) * (1. - smoothstep(.75, .95, cover)); }
float snow_at(vec3 p, float bias) {
  return step(hash(floor(p.xz * TEXEL)) * .35 + noise(p.xz * 1.3) * .65 + .02, snow * 1.25 + bias); }
"""

TERRAIN_VS = COMMON + """
in vec3 in_pos; in float in_top; in uvec4 in_data;
out vec3 p; flat out vec3 n; out float ao; flat out float top; flat out int biome; flat out float depth;
void main() { p = in_pos; n = NORMAL[in_data.x]; ao = float(in_data.z) / 255.; top = in_top;
  biome = int(in_data.y); depth = float(in_data.w); gl_Position = view_proj * vec4(p, 1); }
"""

TERRAIN_FS = COMMON + LIGHT + """
in vec3 p; flat in vec3 n; in float ao; flat in float top; flat in int biome; flat in float depth;
uniform usampler2D tiles;       // biome, moisture, height + 64, -
uniform int DIRT, DIRT2, CLIFF, CLIFF2, SAND;
out vec4 colour;
bool water_biome(int b) { return b == 0 || b == 11 || b == 12; }
void main() {
  vec3 q = snap(p - n * .01);
  vec2 cell = floor(p.xz * TEXEL);
  vec3 c;
  bool grassy = biome >= 2 && biome <= 7 || biome == 9;
  if (n.y > .5) {
    // Borders between kinds of ground fray into each other, texel by texel.
    vec2 j = (vec2(hash(cell), hash(cell + 71.)) - .5) * 1.25;
    ivec2 at = clamp(ivec2(floor(q.xz + j)), ivec2(0), textureSize(tiles, 0) - 1);
    uvec4 t = texelFetch(tiles, at, 0);
    int b = int(t.r);
    if (water_biome(b) != water_biome(biome) || (b == 8) != (biome == 8)) b = biome;
    c = pal[b];
    float h = hash(cell);
    c *= .84 + .30 * (noise(q.xz * .55) * .6 + noise(q.xz * 2.1) * .4);
    if (b >= 2 && b <= 7 || b == 9) c *= h > .90 ? 1.22 : h < .12 ? .84 : 1.;
    else if (b == 8) c *= .86 + .25 * step(.5, noise(q.xz * vec2(3., 2.))) + (h > .93 ? -.15 : 0.);
    else c *= h > .94 ? .86 : h < .05 ? 1.08 : 1.;
    c *= mix(1.06, .90, float(t.g) / 255.);
    float lying = b == 10 ? 1. : snow <= 0. ? 0. : snow_at(q, (q.y - 2.5) * .045 - (b == 1 ? .2 : 0.));
    if (!water_biome(biome)) c = mix(c, pal[10] * (.93 + .07 * h), lying);
    c *= 1. - .25 * wetness * (1. - lying);
  } else {
    float down = top - q.y;
    float along = abs(n.x) > .5 ? q.z : q.x;
    float h = hash(vec3(floor(along * TEXEL), floor(q.y * TEXEL), n.x));
    float strata = noise(vec2(along * .9, q.y * 3.));
    if (biome == 1 || biome == 0) c = pal[SAND] * (.88 + .2 * step(.5, strata));
    else if (grassy) {
      float stony = smoothstep(.6, 1.6, down + strata * .7);
      c = stony > .5 ? mix(pal[CLIFF2], pal[CLIFF], step(.42, strata)) : mix(pal[DIRT2], pal[DIRT], step(.38, strata));
      if (down < .13 + .25 * hash(vec2(floor(along * TEXEL), 3.))) c = pal[biome] * .88;   // overhanging turf
    } else c = mix(pal[CLIFF2], pal[CLIFF], step(.4, strata)) * (biome == 10 && down < .3 ? 1.7 : 1.);
    c *= h > .9 ? 1.14 : h < .1 ? .85 : 1.;
    if (down < .16 && snow > .02 + hash(vec2(floor(along * TEXEL), 9.)) * .9 && !water_biome(biome)) c = pal[10] * .95;
  }
  if (water_biome(biome)) c *= .8;
  colour = vec4(air(shade(c, q, n, ao, 0.), p), 1);
}
"""

WATER_FS = COMMON + LIGHT + """
in vec3 p; flat in vec3 n; in float ao; flat in float top; flat in int biome; flat in float depth;
uniform sampler2D shore;        // distance to land in tiles / 8
uniform vec3 zenith; uniform float ice, world_size;
out vec4 colour;
void main() {
  if (n.y < .5) {                                                    // waterfall
    float along = floor((abs(n.x) > .5 ? p.z : p.x) * TEXEL) / TEXEL;
    float s = noise(vec2(along * 5., floor(p.y * TEXEL) / TEXEL * 1.6 + time * 3.2));
    vec3 c = shade(mix(vec3(.25, .58, .75), vec3(.95), step(.52, s)), p, vec3(0, 1, 0), 1., .5);
    colour = vec4(air(c, p), .93); return;
  }
  vec3 q = snap(p - n * .01);
  vec3 view = normalize(eye - p);
  bool outside = any(lessThan(p.xz, vec2(0))) || any(greaterThan(p.xz, vec2(world_size)));
  float far = outside ? 1. : texture(shore, q.xz / world_size).r;
  float d = biome == 0 ? smoothstep(.02, 1., far) : clamp(depth / 5., .0, 1.);
  vec3 c = mix(vec3(.10, .52, .60), vec3(.012, .13, .33), floor(d * 6. + hash(floor(p.xz * TEXEL)) * .8) / 6.);
  float a = mix(.66, .95, d);
  float speed = biome == 11 ? 1.6 : .55;
  vec2 f = q.xz * (biome == 0 ? .8 : 1.15);
  float w = noise(f + vec2(time * .35, time * .22) * speed) + noise(f * 1.9 - vec2(time * .28, -time * .33) * speed);
  float fine = exp(-distance(p, eye) / 170.);
  c *= .90 + .22 * step(1.08, w);
  float crest = step(abs(w - 1.34 + .10 * length(wind)), .022) * step(.45, noise(q.xz * .35 + time * .05)) * fine;
  float tide = .5 + .5 * sin(time * .9 + noise(q.xz * .5) * 6.);
  float foam = outside ? 0. : step(far * 8., (biome == 0 ? .62 + .40 * tide : .60) * (.55 + .7 * noise(q.xz * 3. + time * .25)));
  float fresnel = pow(1. - max(view.y, 0.), 3.);
  vec3 lit = mix(shade(c, p, n, 1., .3), mix(zenith, horizon, fresnel), .16 + .55 * fresnel);
  vec3 half_way = normalize(light_dir + view);
  float glint = step(.70, noise(f * 4.5 + time * .8) * smoothstep(.90, .995, half_way.y + .02 * w)) * fine;
  lit += light_colour * glint * .55 * shadow(p, n);
  lit = mix(lit, shade(vec3(.86, .93, .96), p, n, 1., .2), max(crest * .35, foam * .85));
  if (biome != 0 && ice > 0.) {                                      // fresh water freezes from the banks in
    float frozen = step(noise(q.xz * .9) * .5 + far * .9 + (biome == 11 ? .42 : 0.), ice * 1.45 - .05);
    vec3 sheet = mix(vec3(.52, .72, .84), vec3(.82, .91, .96), step(.55, noise(q.xz * vec2(1.4, 3.))));
    if (snow_at(q, -.15) > .5) sheet = pal[10];
    lit = mix(lit, shade(sheet, p, n, 1., 0.), frozen); a = mix(a, 1., frozen);
  }
  colour = vec4(air(lit, p), a);
}
"""

PLANT_VS = COMMON + """
in vec3 in_pos; in uvec4 in_data;                     // normal, material, sway, random
in vec3 at; in float scale; in float turn; in float hue;
uniform ivec2 deciduous; uniform float leaves; uniform int PETAL;
out vec3 p; flat out vec3 n; flat out int mat_id; flat out float h; out float height;
void main() {
  mat_id = int(in_data.y); h = hue;
  float c = cos(turn), s = sin(turn); mat3 r = mat3(c, 0, -s, 0, 1, 0, s, 0, c);
  n = round(r * NORMAL[in_data.x]);
  vec3 local = r * (in_pos * scale);
  height = in_pos.y;
  float gust = sin(time * 1.7 + at.x * .45 + at.z * .3) * .6 + sin(time * 3.1 + at.x * 1.3 + in_pos.y * 2.) * .4;
  local.xz += wind * float(in_data.z) / 255. * (.10 + .16 * gust);
  p = at + local;
  gl_Position = view_proj * vec4(p, 1);
  bool falls = mat_id >= deciduous.x && mat_id <= deciduous.y || mat_id == PETAL;
  if (falls && leaves < .99 && float(in_data.w) / 255. > leaves + (hue - .5) * .25) gl_Position = vec4(2, 2, 2, 1);
}
"""

PLANT_FS = COMMON + LIGHT + """
in vec3 p; flat in vec3 n; flat in int mat_id; flat in float h; in float height;
uniform ivec2 foliage; uniform int PETAL; uniform bool cloud; uniform float cloud_alpha, view_dist;
uniform vec4 reveal[4];              // people to keep in sight: screen x, y, distance, radius
out vec4 colour;
const vec3 PETALS[5] = vec3[](vec3(.95,.12,.15), vec3(1.,.66,.05), vec3(.85,.82,.92), vec3(.25,.20,.88), vec3(.92,.22,.52));
void main() {
  if (cloud) {
    // Clouds close to the viewer dissolve so that they never hide the land below.
    float near = smoothstep(view_dist * 1.15, view_dist * 2.0, distance(p, eye)) * cloud_alpha;
    if (hash(floor(gl_FragCoord.xy)) > near) discard;
    vec3 c = vec3(.92) * (sky_light * (.75 + .35 * n.y) + light_colour * (.16 + .22 * max(dot(n, light_dir), 0.)));
    colour = vec4(air(c + flash * .6, p), 1); return;
  }
  for (int i = 0; i < 4; i++) {
    vec2 off = (gl_FragCoord.xy - reveal[i].xy) / max(reveal[i].w, .001);
    if (reveal[i].w > 0. && height > .35 && distance(p, eye) < reveal[i].z - .4
        && hash(floor(gl_FragCoord.xy)) > smoothstep(.45, 1., length(off)) * .9 + .06) discard;
  }
  vec3 c = mat_id == PETAL ? PETALS[int(h * 4.99)] : pal[mat_id];
  bool leaf = mat_id >= foliage.x && mat_id <= foliage.y;
  if (leaf) c *= vec3(1. + (h - .5) * .34, 1. + (h - .5) * .16, 1. - (h - .5) * .2);
  c *= .93 + .14 * hash(floor(p * 7.));
  if (n.y > .5 && snow > 0. && snow_at(p, -.06 + (p.y - 4.) * .03) > .5) c = pal[10];
  c *= 1. - .16 * wetness;
  colour = vec4(air(shade(c, p, n, mix(.62, 1., smoothstep(0., .9, height)), leaf ? .28 : 0.), p), 1);
}
"""

DEPTH_FS = """
#version 330
void main() {}
"""

SCREEN_VS = """
#version 330
out vec2 uv;
void main() { uv = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(uv * 2. - 1., 1, 1); }
"""

SKY_FS = """
#version 330
in vec2 uv; out vec4 colour;
uniform vec3 horizon, zenith, eye; uniform mat4 inverse_vp; uniform float stars;
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
void main() {
  vec4 w = inverse_vp * vec4(uv * 2. - 1., 1, 1);
  vec3 d = normalize(w.xyz / w.w - eye);
  vec3 c = mix(horizon, zenith, smoothstep(0., .5, d.y));
  vec2 s = floor(vec2(atan(d.z, d.x) * 160., d.y * 240.));
  if (d.y > .02 && hash(s) > .993) c += stars * hash(s + 3.) * .7;
  colour = vec4(c, 1);
}
"""

PARTICLE_VS = COMMON + """
uniform vec3 focus; uniform int mode;                 // 0 rain, 1 snow, 2 fireflies
uniform float reach, world_size; uniform usampler2D tiles;
out float glow;
void main() {
  int id = mode == 0 ? gl_VertexID / 2 : gl_VertexID;
  vec3 seed = vec3(hash(vec2(id, 1)), hash(vec2(id, 2)), hash(vec2(id, 3)));
  vec3 box = vec3(reach * 2., 26, reach * 2.), q;
  glow = 1.;
  if (mode == 2) {
    vec2 lo = focus.xz - reach;
    vec2 at = lo + mod(seed.xz * box.xz - lo, box.xz);
    at += vec2(sin(time * .5 + seed.x * 40.), cos(time * .43 + seed.z * 40.)) * 1.2;
    uvec4 t = texelFetch(tiles, clamp(ivec2(at), ivec2(0), ivec2(world_size) - 1), 0);
    q = vec3(at.x, (float(t.b) - 64.) * .5 + .5 + seed.y * 1.4 + sin(time + seed.x * 9.) * .25, at.y);
    glow = t.r >= 2u && t.r <= 7u ? max(0., sin(time * 1.3 + seed.y * 50.)) : 0.;
  } else {
    float speed = mode == 0 ? 24. : 2.2 + seed.y;
    vec3 v = vec3(wind.x * speed * .5, -speed, wind.y * speed * .5);
    vec3 lo = focus - vec3(reach, 3, reach);
    q = seed * box + v * time;
    if (mode == 1) q.xz += vec2(sin(time * .9 + seed.x * 30.), cos(time * .8 + seed.z * 30.)) * .5;
    q = lo + mod(q - lo, box);
    if (mode == 0 && (gl_VertexID & 1) == 1) q -= v * .032;
  }
  gl_Position = glow > 0. ? view_proj * vec4(q, 1) : vec4(2, 2, 2, 1);
  gl_PointSize = mode == 2 || seed.x > .6 ? 2. : 1.;
}
"""
PARTICLE_FS = """
#version 330
in float glow; uniform vec4 tint; out vec4 colour;
void main() { colour = vec4(tint.rgb, tint.a * glow); }
"""

POST_FS = """
#version 330
in vec2 uv; out vec4 colour;
uniform sampler2D scene, depth_map; uniform vec2 planes; uniform float focus_dist;
float z(ivec2 p) { float d = texelFetch(depth_map, clamp(p, ivec2(0), textureSize(depth_map, 0) - 1), 0).r * 2. - 1.;
  return 2. * planes.x * planes.y / (planes.y + planes.x - d * (planes.y - planes.x)); }
const float BAYER[16] = float[](0.,8.,2.,10.,12.,4.,14.,6.,3.,11.,1.,9.,15.,7.,13.,5.);
void main() {
  ivec2 p = ivec2(gl_FragCoord.xy);
  vec3 c = texelFetch(scene, p, 0).rgb;
  float d = z(p);
  // Object outlines, strongest in the middle distance, so forms separate like inked sprites.
  float l = z(p + ivec2(-1, 0)), r = z(p + ivec2(1, 0)), u = z(p + ivec2(0, 1)), b = z(p + ivec2(0, -1));
  float jump = max(max(l, r) - d - abs(min(l, r) - d), max(u, b) - d - abs(min(u, b) - d));
  float edge = smoothstep(.25, .9, jump * 44. / focus_dist) * (1. - smoothstep(focus_dist * 1.2, focus_dist * 2.4, d));
  c *= 1. - .36 * edge;
  c = c * (1. + c * .12) / (1. + c * .62);                                 // gentle highlight rolloff
  c = pow(c, vec3(1. / 2.2));
  c = mix(vec3(dot(c, vec3(.3, .59, .11))), c, 1.12);
  vec2 e = uv - .5; c *= 1. - dot(e, e) * .32;
  float t = (BAYER[(p.x & 3) + (p.y & 3) * 4] + .5) / 16. - .5;
  colour = vec4(floor(c * 40. + t * .8 + .5) / 40., 1);                    // limited palette, ordered dither
}
"""
BLIT_FS = """
#version 330
out vec4 colour; uniform sampler2D image; uniform int pixel;
void main() { colour = texelFetch(image, ivec2(gl_FragCoord.xy) / pixel, 0); }
"""
HUD_FS = """
#version 330
in vec2 uv; out vec4 colour; uniform sampler2D image;
void main() { colour = texture(image, vec2(uv.x, 1. - uv.y)); }
"""

PEOPLE_VS = COMMON + """
in vec3 in_pos; in uvec4 in_data;
in vec3 at; in float turn; in vec3 skin_col; in vec3 hair_col; in vec3 cloth_col;
out vec3 p; flat out vec3 n; flat out int part_id;
flat out vec3 v_skin; flat out vec3 v_hair; flat out vec3 v_cloth;
void main() {
  part_id = int(in_data.y) + 1;
  float c = cos(turn), s = sin(turn); mat3 r = mat3(c, 0, -s, 0, 1, 0, s, 0, c);
  n = round(r * NORMAL[in_data.x]);
  v_skin = skin_col; v_hair = hair_col; v_cloth = cloth_col;
  p = at + r * in_pos;
  gl_Position = view_proj * vec4(p, 1);
}
"""

PEOPLE_FS = COMMON + LIGHT + """
in vec3 p; flat in vec3 n; flat in int part_id;
flat in vec3 v_skin; flat in vec3 v_hair; flat in vec3 v_cloth;
uniform vec3 boots_col, wood_col;
out vec4 colour;
void main() {
  vec3 c = part_id == 1 ? v_skin :
           part_id == 2 ? v_hair :
           part_id == 3 ? v_cloth :
           part_id == 4 ? boots_col : wood_col;
  c *= .95 + .10 * hash(floor(p * 12.));
  colour = vec4(air(shade(c, p, n, .92, 0.), p), 1);
}
"""

BUILDING_VS = COMMON + """
in vec3 in_pos; in uvec4 in_data;
in vec3 at; in float lit;
out vec3 p; flat out vec3 n; flat out int part_id; flat out float v_lit;
void main() {
  part_id = int(in_data.y) + 1;
  n = NORMAL[in_data.x];
  v_lit = lit;
  p = at + in_pos;
  gl_Position = view_proj * vec4(p, 1);
}
"""

BUILDING_FS = COMMON + LIGHT + """
in vec3 p; flat in vec3 n; flat in int part_id; flat in float v_lit;
uniform vec3 b_cols[8];
uniform vec3 win_lit, fire_lit;
out vec4 colour;
void main() {
  int idx = clamp(part_id - 1, 0, 7);
  if (part_id == 7) {
    float flick = .85 + .30 * sin(time * 7.5 + p.x * 3.1 + p.z * 2.7);
    vec3 glow = fire_lit * flick;
    colour = vec4(air(glow, p), 1);
    return;
  }
  if (part_id == 6 && v_lit > .5) {
    float flick = .92 + .12 * sin(time * 2.2 + p.x * 1.7);
    colour = vec4(air(win_lit * flick, p), 1);
    return;
  }
  vec3 c = b_cols[idx];
  c *= .92 + .16 * hash(floor(p * 8.));
  if (n.y > .5 && snow > 0. && part_id != 5 && snow_at(p, -.02) > .5) c = pal[10];
  colour = vec4(air(shade(c, p, n, .90, 0.), p), 1);
}
"""
