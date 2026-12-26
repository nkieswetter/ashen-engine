#version 330
in vec3 world_pos;
in vec3 world_normal;
in vec3 albedo;
in vec3 material;
in float reflectivity;
uniform sampler2D mirror_map;
uniform bool mirror_pass, mirror_enabled;
uniform float plane_z, surface_time;
uniform vec2 viewport_px;
centroid in vec4 light_clip;
uniform sampler2D caster_slope_map;
uniform sampler2D shadow_map;
uniform vec3 light_dir, light_color, eye, horizon;
uniform float power, ambient, fog_density;
uniform bool shadows_on;
out vec4 out_color;

float grain(vec3 p) {
    vec3 cell = floor(p);
    vec3 f = fract(p);
    f = f*f*(3.0-2.0*f);
    float result = 0.0;
    for (int i = 0; i < 8; ++i) {
        vec3 o = vec3(i & 1, (i >> 1) & 1, (i >> 2) & 1);
        vec3 k = mix(1.0-f, f, o);
        vec3 h = fract((cell+o)*vec3(.1031,.11369,.13787));
        h += dot(h,h.yzx+19.19);
        result += k.x*k.y*k.z*fract((h.x+h.y)*h.z);
    }
    return result;
}
float visibility() {
    vec3 uv = light_clip.xyz / light_clip.w * 0.5 + 0.5;
    // The receiver triangle is a plane in orthographic shadow coordinates.
    // Compute derivatives before branching so helper lanes remain defined.
    vec3 plane = cross(dFdx(uv), dFdy(uv));
    // The map is fitted to casters only. A receiver beyond its far depth can
    // still be in shadow, so only the near side and the XY edges mean lit.
    if (!shadows_on || any(lessThan(uv, vec3(0))) || any(greaterThan(uv.xy, vec2(1))))
        return 1.0;
    ivec2 size = textureSize(shadow_map, 0);
    vec2 texelPosition = uv.xy * vec2(size);
    ivec2 center = ivec2(floor(texelPosition));
    vec2 depthPerTexel = vec2(0);
    if (abs(plane.z) > 1e-6 * length(plane))
        depthPerTexel = -plane.xy / plane.z / vec2(size);

    // Allow for subpixel raster snapping and depth roundoff. The slope term
    // is a fraction of a texel, independent of surface material and shading normal.
    float tolerance = 0.000002 + min(dot(abs(depthPerTexel), vec2(1.0 / 128.0)), 0.00008);
    float sum = 0.0;
    for (int j = -1; j <= 1; ++j) {
        for (int i = -1; i <= 1; ++i) {
            ivec2 texel = center + ivec2(i, j);
            if (any(lessThan(texel, ivec2(0))) || any(greaterThanEqual(texel, size))) {
                sum += 1.0;
                continue;
            }
            vec2 delta = vec2(texel) + 0.5 - texelPosition;
            // At a facet join the receiver and the winning caster can be
            // different planes. Require occlusion at both ends of this tap.
            // A coplanar tap has the same depth offset in either direction.
            vec2 casterSlope = texelFetch(caster_slope_map, texel, 0).rg;
            float offset = min(dot(depthPerTexel, delta), dot(casterSlope, delta));
            float receiverDepth = clamp(uv.z + offset, 0.0, 1.0);
            sum += step(receiverDepth - tolerance, texelFetch(shadow_map, texel, 0).r);
        }
    }
    return sum / 9.0;
}

void main() {
    float lit = visibility();
    if (mirror_pass && (world_pos.z < plane_z+.002 || reflectivity > 0.0)) discard;
    vec3 n = normalize(world_normal);
    vec3 v = normalize(eye-world_pos);
    float nl = max(dot(n,light_dir),0.0);
    float variation = material.z * (.55*(grain(world_pos*2.5)-.5)+.38*(grain(world_pos*18.0)-.5));
    vec3 base = albedo*(1.0+variation);
    vec3 sky = mix(vec3(.50,.43,.39), vec3(.81,.94,1.13), .5+.5*n.z);
    vec3 half_angle = normalize(light_dir+v);
    float shine = pow(max(dot(n,half_angle),0.0), mix(170.0,5.0,material.x*material.x));
    vec3 spec = mix(vec3(.055),base,material.y) * (1.0-.72*material.x) * shine;
    float rim = pow(1.0-max(dot(n,v),0.0), 3.0);
    vec3 radiance = ambient*sky*base + lit*power*light_color*(base*nl+spec*nl*2.8);
    radiance += material.y * (.08+.28*rim)*sky*base;
    vec3 rgb = pow(1.0-exp(-max(radiance,vec3(0))), vec3(1.0/2.2));
    rgb = mix(horizon,rgb,exp(-fog_density*length(eye-world_pos)));
    if (!mirror_pass && mirror_enabled && reflectivity > 0.0) {
        vec2 pos = world_pos.xy;
        float d = length(eye-world_pos);
        float w1 = sin(pos.y*4.3 + pos.x*.69 + surface_time*1.4);
        float w2 = sin(pos.y*11.7 - pos.x*1.4 - surface_time*1.85);
        vec2 uv = gl_FragCoord.xy / viewport_px;
        vec2 ripple = vec2(.0018*(w1+w2*.44), .0052*(w1+w2*.62))/(1.0+.025*d);
        vec3 reflected = texture(mirror_map,clamp(uv+ripple,vec2(.002),vec2(.998))).rgb;
        float grazing = pow(1.0-abs(dot(n,v)),2.0);
        rgb = mix(rgb,reflected,reflectivity*(.20+.79*grazing));
    }
    out_color = vec4(rgb,1);
}
