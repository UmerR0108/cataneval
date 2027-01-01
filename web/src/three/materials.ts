import * as THREE from "three";

type Uniform<T = unknown> = { value: T };
/** Shared clock for everything that moves in a shader. */
export const time = { value: 0 };
/** Filled in by assets.ts; every material points at the same slots. */
export const maps = {
  color: { value: null } as Uniform<THREE.Texture | null>, normal: { value: null } as Uniform<THREE.Texture | null>,
  water: { value: null } as Uniform<THREE.Texture | null>, foam: { value: null } as Uniform<THREE.Texture | null>,
  cloud: { value: null } as Uniform<THREE.Texture | null>,
};
export const foliageMap = new THREE.Texture();

const NOISE = /* glsl */ `
float h21(vec2 p){ p = fract(p*vec2(123.34, 345.45)); p += dot(p, p+34.345); return fract(p.x*p.y); }
float vn(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(h21(i),h21(i+vec2(1,0)),f.x), mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x), f.y); }
`;
const SWAY = /* glsl */ `
  float gust = sin(uTime*1.4 + vWP.x*.35 + vWP.z*.25) + .5*sin(uTime*2.7 + vWP.x*.9 + vWP.z*1.3);
  transformed.x += sway*gust; transformed.z += sway*gust*.5;`;
/** Parts that arrive one after another: the order rides on each instance, so nothing is recomputed in JS. */
const arrive = (grow: boolean) => /* glsl */ `
  #ifdef USE_INSTANCING
  { float t = clamp((uG*(1.+uLap) - aOrder)/uLap, 0., 1.);
    ${grow ? "t = t*t*(3.-2.*t); transformed.y *= max(t, .001);" : `
    float fall = 1. - t*t; transformed *= min(1., t*4.);
    vec3 up = vec3(instanceMatrix[0].y/dot(instanceMatrix[0].xyz,instanceMatrix[0].xyz), instanceMatrix[1].y/dot(instanceMatrix[1].xyz,instanceMatrix[1].xyz), instanceMatrix[2].y/dot(instanceMatrix[2].xyz,instanceMatrix[2].xyz));
    transformed += up*fall*uDrop;`} }
  #endif`;
const ARRIVE_HEAD = "attribute float aOrder; uniform float uG, uLap, uDrop;";

/** Ground: one scanned surface per terrain seen from above, rock wrapped on three axes, dirt and snow blended by height. */
function groundMaterial() {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 1 });
  m.onBeforeCompile = (s) => {
    s.uniforms.uC = maps.color; s.uniforms.uN = maps.normal;
    s.vertexShader = s.vertexShader
      .replace("#include <common>", "#include <common>\nattribute vec4 lay; varying vec4 vLay; varying vec3 vWP;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvWP = (modelMatrix*vec4(transformed,1.)).xyz; vLay = lay;");
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", /* glsl */ `#include <common>
        varying vec4 vLay; varying vec3 vWP; uniform highp sampler2DArray uC, uN;
        vec3 gN; float gR;`)
      .replace("#include <color_fragment>", /* glsl */ `
        vec3 W = normalize(inverseTransformDirection(normalize(vNormal), viewMatrix));
        float L = floor(vLay.x+.5), size = L > 4.5 ? .12 : .19;
        vec2 uv = vWP.xz*size;
        vec3 big = texture(uC, vec3(vWP.xz*.043+.31, 6.)).rgb;
        vec3 cg = texture(uC, vec3(uv, L)).rgb*4., ng = texture(uN, vec3(uv, L)).rgb;
        vec3 cd = texture(uC, vec3(vWP.xz*.23+.37, 6.)).rgb*4., nd = texture(uN, vec3(vWP.xz*.23+.37, 6.)).rgb;
        // Let clods and stones poke through first, which gives a torn edge instead of a soft glow.
        float macro = (big.g*4.-1.);
        float dirt = smoothstep(.4, .6, vLay.z + (cd.g-cg.g)*.14 + macro*.22);
        vec3 tint = vColor.rgb, earth = vec3(.34,.225,.13)*(.35+.65*max(vColor.r,vColor.g)/.24);
        vec3 col = mix(tint*mix(vec3(1.), cg, .92), min(earth, vec3(.5))*mix(vec3(1.), cd, .85), dirt);
        vec2 t2 = mix(ng.xy, nd.xy, dirt)*2.-1.;
        vec3 bump = vec3(t2.x, 0., -t2.y); gR = mix(ng.z, nd.z, dirt);
        float rk = vLay.y;
        if (rk > .02) {
          vec3 w = pow(abs(W), vec3(5.)); w /= w.x+w.y+w.z;
          vec3 q = vWP*.155; vec2 dx = vec2(0.), ux = vec2(q.z,-q.y), uy = q.xz, uz = vec2(q.x,-q.y);
          vec3 cr = texture(uC, vec3(ux,4.)).rgb*w.x + texture(uC, vec3(uy,4.)).rgb*w.y + texture(uC, vec3(uz,4.)).rgb*w.z;
          vec3 nx = texture(uN, vec3(ux,4.)).rgb, ny = texture(uN, vec3(uy,4.)).rgb, nz = texture(uN, vec3(uz,4.)).rgb;
          cr *= 4.; cr = mix(vec3(dot(cr, vec3(.333))), cr, .45);
          rk = smoothstep(.35, .62, rk + (cr.g-1.)*.22);
          vec3 b = w.x*vec3(0., ny_(nx)) + w.y*vec3(ny.x*2.-1., 0., 1.-ny.y*2.) + w.z*vec3(nz.xy*2.-1., 0.);
          col = mix(col, tint*pow(cr, vec3(1.25)), rk); bump = mix(bump, b*1.5, rk); gR = mix(gR, nx.z*w.x+ny.z*w.y+nz.z*w.z, rk);
          float sn = smoothstep(.42, .58, vLay.w + (W.y-.8)*.5 - (cr.g-1.)*.16);
          col = mix(col, vec3(.84,.885,.93), sn); bump *= 1.-sn*.75; gR = mix(gR, .55, sn);
        }
        col *= 1. + macro*.24;
        gN = bump;
        diffuseColor.rgb = col;`)
      .replace("vec3 gN; float gR;", "vec3 gN; float gR;\nvec2 ny_(vec3 n){ return vec2(n.y*2.-1., n.x*2.-1.); }")
      .replace("#include <roughnessmap_fragment>", "float roughnessFactor = clamp(gR*1.1, .3, 1.);")
      .replace("#include <normal_fragment_maps>", "normal = normalize((viewMatrix*vec4(normalize(W + gN*1.15), 0.)).xyz);");
  };
  m.customProgramCacheKey = () => "ground";
  return m;
}
export const groundMat = groundMaterial();

interface Build { g: Uniform<number>; lap: number; drop: number; grow: boolean }
/** Sheep move in the shader: legs swing from the hip, and the neck and head lower to the grass. */
const GAIT = /* glsl */ `
  attribute vec2 part; attribute vec3 aGait;
  vec3 turnX(vec3 p, float a){ float c = cos(a), s = sin(a); return vec3(p.x, c*p.y - s*p.z, s*p.y + c*p.z); }
  vec3 gait(vec3 p, float solidPoint){
    if (part.x > .5) { float front = step(part.x, 2.5), pair = (part.x < 1.5 || part.x > 3.5) ? 0. : 3.1416; vec3 hip = vec3(0., .6, front > .5 ? .3 : -.36)*solidPoint; return turnX(p-hip, sin(aGait.x+pair)*aGait.y)+hip; }
    if (part.y > 0.) { vec3 neck = vec3(0., .84, .36)*solidPoint; return turnX(p-neck, aGait.z*part.y)+neck; }
    return p;
  }`;

/** Solid things. A per-vertex layer picks planks, bark, slate, brick or rock, projected along the nearest axis. */
export function solid(opts: THREE.MeshStandardMaterialParameters = {}, build?: Build, gait = false) {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9, ...opts });
  m.onBeforeCompile = (s) => {
    s.uniforms.uTime = time; s.uniforms.uC = maps.color; s.uniforms.uN = maps.normal;
    if (build) { s.uniforms.uG = build.g; s.uniforms.uLap = { value: build.lap }; s.uniforms.uDrop = { value: build.drop }; }
    s.vertexShader = s.vertexShader
      .replace("#include <common>", `#include <common>\nattribute float sway, tex; uniform float uTime; varying vec3 vWP, vLP, vLN; flat varying float vTex;${build ? ARRIVE_HEAD : ""}${gait ? GAIT : ""}`)
      .replace("#include <beginnormal_vertex>", `#include <beginnormal_vertex>${gait ? "\nobjectNormal = gait(objectNormal, 0.);" : ""}`)
      .replace("#include <begin_vertex>", `#include <begin_vertex>
        mat4 wm = modelMatrix; vLP = position; vLN = normal; vTex = tex;${gait ? "\ntransformed = gait(transformed, 1.);" : ""}
        #ifdef USE_INSTANCING
          wm = modelMatrix*instanceMatrix;
          vLP *= vec3(length(instanceMatrix[0].xyz), length(instanceMatrix[1].xyz), length(instanceMatrix[2].xyz)); vLP += instanceMatrix[3].yzx*.7;
        #endif
        vWP = (wm*vec4(transformed,1.)).xyz;${SWAY}${build ? arrive(build.grow) : ""}`);
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vWP, vLP, vLN; flat varying float vTex; uniform highp sampler2DArray uC, uN; vec2 sUv; vec3 sN = vec3(.5,.5,.9);${NOISE}`)
      .replace("#include <color_fragment>", /* glsl */ `#include <color_fragment>
        vec3 an = abs(vLN);
        sUv = an.y > .72 ? vLP.xz : an.x > an.z ? vec2(vLP.z,-vLP.y) : vec2(vLP.x,-vLP.y);
        float T = floor(vTex+.5);
        sUv *= T < 4.5 ? .42 : T < 6.5 ? .8 : T < 7.5 ? .5 : T < 8.5 ? .55 : T < 10.5 ? .42 : 1.35;
        // Sampled outside the branch so the mip level stays right at edges.
        vec3 sc = texture(uC, vec3(sUv, max(T,0.))).rgb*4.; vec3 sn3 = texture(uN, vec3(sUv, max(T,0.))).rgb;
        if (T > -.5) { diffuseColor.rgb *= mix(vec3(1.), sc, .8); sN = sn3; }
        else diffuseColor.rgb *= .93 + .14*vn(vLP.xy*9.+vLP.z*7.);`)
      .replace("#include <roughnessmap_fragment>", "float roughnessFactor = vTex > -.5 ? clamp(sN.z*1.05,.35,1.) : roughness;")
      .replace("#include <normal_fragment_maps>", /* glsl */ `
        if (vTex > -.5) {
          vec3 q0 = dFdx(-vViewPosition), q1 = dFdy(-vViewPosition); vec2 s0 = dFdx(sUv), s1 = dFdy(sUv);
          vec3 p1 = cross(q1, normal), p0 = cross(normal, q0), Tg = p1*s0.x + p0*s1.x, Bt = p1*s0.y + p0*s1.y;
          float det = max(dot(Tg,Tg), dot(Bt,Bt)), k = det == 0. ? 0. : inversesqrt(det);
          normal = normalize(normal + (Tg*(sN.x*2.-1.) - Bt*(sN.y*2.-1.))*k*.9);
        }`);
  };
  m.customProgramCacheKey = () => `solid${build ? (build.grow ? "g" : "d") : ""}${gait ? "s" : ""}`;
  return m;
}
/** Shadows for parts that are still arriving. */
export function solidDepth(build: Build) {
  const m = new THREE.MeshDepthMaterial();
  m.onBeforeCompile = (s) => {
    s.uniforms.uG = build.g; s.uniforms.uLap = { value: build.lap }; s.uniforms.uDrop = { value: build.drop };
    s.vertexShader = s.vertexShader.replace("#include <common>", `#include <common>\n${ARRIVE_HEAD}`).replace("#include <begin_vertex>", `#include <begin_vertex>${arrive(build.grow)}`);
  };
  m.customProgramCacheKey = () => `depth${build.grow}`;
  return m;
}
export const sheepMat = solid({ roughness: 0.95 }, undefined, true);
export const sheepDepth = (() => {
  const m = new THREE.MeshDepthMaterial();
  m.onBeforeCompile = (s) => { s.vertexShader = s.vertexShader.replace("#include <common>", `#include <common>\n${GAIT}`).replace("#include <begin_vertex>", "#include <begin_vertex>\ntransformed = gait(transformed, 1.);"); };
  m.customProgramCacheKey = () => "sheepdepth";
  return m;
})();
export const decoMat = solid({ side: THREE.DoubleSide });
export const pieceMat = solid({ roughness: 0.62 });
export const ghostMat = solid({ roughness: 0.6, transparent: true, opacity: 0.72, depthWrite: true });

/** Needles, leaves, grass and wheat cut out of an atlas. */
function leafMaterial() {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.82, map: foliageMap, alphaTest: 0.42, alphaToCoverage: true, side: THREE.DoubleSide, envMapIntensity: 0.8 });
  m.onBeforeCompile = (s) => {
    s.uniforms.uTime = time;
    s.vertexShader = s.vertexShader
      .replace("#include <common>", "#include <common>\nattribute float sway; uniform float uTime;")
      .replace("#include <begin_vertex>", `#include <begin_vertex>\nvec3 vWP = (modelMatrix*vec4(transformed,1.)).xyz;${SWAY}`);
    s.fragmentShader = s.fragmentShader
      .replace("#include <map_fragment>", /* glsl */ `
        vec4 lf = texture2D(map, vMapUv); vec2 px = vMapUv*1024.;
        float lod = max(0., .5*log2(max(dot(dFdx(px),dFdx(px)), dot(dFdy(px),dFdy(px)))));
        // Keep thin needles from dissolving as they shrink.
        diffuseColor.a = min(1., lf.a*(1.+lod*.32));
        diffuseColor.rgb *= lf.rgb*2.35;`)
      .replace("#include <normal_fragment_begin>", "float faceDirection = 1.; vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;");
  };
  m.customProgramCacheKey = () => "leaf";
  return m;
}
export const leafMat = leafMaterial();

/** Sea: measured depth under the surface, drifting wave maps, sky reflections, and foam that runs up the beach. */
export function waterMaterial(bed: THREE.Texture, extent: number) {
  const m = new THREE.MeshStandardMaterial({ color: "#ffffff", roughness: 0.1, metalness: 0, envMapIntensity: 1.15 });
  m.onBeforeCompile = (s) => {
    Object.assign(s.uniforms, { uTime: time, uBed: { value: bed }, uWater: maps.water, uFoam: maps.foam, uC: maps.color });
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vWP;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvWP = (modelMatrix*vec4(transformed,1.)).xyz;");
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", /* glsl */ `#include <common>
        varying vec3 vWP; uniform float uTime; uniform sampler2D uBed, uWater, uFoam; uniform highp sampler2DArray uC; vec2 slope; float foamK;${NOISE}`)
      .replace("#include <color_fragment>", /* glsl */ `
        vec2 P = vWP.xz; float dist = length(vViewPosition);
        // Four copies at unrelated sizes, angles and speeds: no visible repeat.
        mat2 r1 = mat2(.8,.6,-.6,.8), r2 = mat2(.28,-.96,.96,.28), r3 = mat2(-.6,.8,-.8,-.6);
        vec3 a = texture2D(uWater, P*.0093 + uTime*vec2(.0021,.0013)).rgb, b = texture2D(uWater, r1*P*.0247 - uTime*vec2(.0046,-.003)).rgb,
             c3 = texture2D(uWater, r2*P*.071 + uTime*vec2(.009,.0075)).rgb, d3 = texture2D(uWater, r3*P*.187 - uTime*vec2(.017,.011)).rgb;
        vec2 sa = a.xy*2.-1., sb = (b.xy*2.-1.)*r1, sc = (c3.xy*2.-1.)*r2, sd = (d3.xy*2.-1.)*r3;
        vec2 cuv = P/${extent.toFixed(1)}+.5;
        float depth = (any(lessThan(cuv,vec2(0.)))||any(greaterThan(cuv,vec2(1.)))) ? 30. : texture2D(uBed, cuv).r;
        float calm = smoothstep(.0, 3.5, depth);
        slope = (sa*.55 + sb*.5 + sc*.42 + sd*.3*(1.-smoothstep(60.,220.,dist)))*mix(.35, 1., calm);
        float crest = a.b*.4 + b.b*.35 + c3.b*.25;
        // The sea floor shows through the shallows and fades with depth; red goes first.
        vec3 floorC = vec3(.52,.42,.26)*texture(uC, vec3((P+slope*.5*min(depth,2.))*.12, 5.)).rgb*4.;
        floorC *= 1. + .5*smoothstep(.56,.8, texture2D(uFoam, P*.055+slope*.05+uTime*.006).r)*exp(-depth*.9);
        float murk = depth + (crest-.5)*1.6*calm;
        vec3 body = mix(vec3(.045,.27,.31), vec3(.012,.085,.15), smoothstep(1.5, 15., murk));
        body = mix(body, vec3(.03,.19,.24), smoothstep(.52,.78,crest)*.5);
        vec3 col = mix(body, floorC*vec3(.8,.95,.95), exp(-max(murk,0.)*vec3(1.05,.55,.5)));
        // Foam: a lip at the waterline, and bands of surf that roll in and thin out.
        float web = texture2D(uFoam, P*.105 + slope*.03 + uTime*vec2(.006,-.004)).r, fine = texture2D(uFoam, r1*P*.29 - uTime*.01).r;
        float wob = vn(P*.33)*6.283, run = depth*2.1 + uTime*.62 + wob*.55 + (vn(P*.9)-.5)*1.4;
        float band = pow(.5+.5*sin(run), 5.)*smoothstep(3., .5, depth)*smoothstep(.0,.25,depth);
        float lip = smoothstep(.34+.16*sin(uTime*.62+wob), .0, depth);
        float amount = clamp(lip + band*.85, 0., 1.);
        foamK = smoothstep(1.-amount, 1.25-amount*.8, web*.75+fine*.45);
        // A few whitecaps out at sea.
        foamK += smoothstep(.77,.9,crest+ (d3.b-.5)*.16)*smoothstep(5.,12.,depth)*smoothstep(.2,.5,web+fine)*.5;
        foamK = clamp(foamK, 0., .95);
        diffuseColor.rgb = mix(col, vec3(.86,.9,.9), foamK);`)
      .replace("#include <roughnessmap_fragment>", "float roughnessFactor = mix(.09 + .2*smoothstep(50.,260.,dist), .8, foamK);")
      .replace("#include <normal_fragment_maps>", "normal = normalize((viewMatrix*vec4(normalize(vec3(-slope.x*.34, 1., -slope.y*.34)), 0.)).xyz);");
  };
  m.customProgramCacheKey = () => "water";
  return m;
}

export const cloudUniforms = { uPart: { value: 0 }, uTime: time, uMap: maps.cloud, uShow: { value: 0 } };
/** Ray-marched cloud pictures on cards, blending from side view to top view as the camera tips over. */
export const cloudMaterial = () =>
  new THREE.ShaderMaterial({
    transparent: true, depthWrite: false, uniforms: cloudUniforms,
    vertexShader: /* glsl */ `
      attribute vec4 aPuff; attribute vec4 aMeta;
      uniform float uPart, uTime; varying vec2 vUv; varying float vA, vShade, vTop; flat varying float vCell;
      void main(){
        vec3 p = aPuff.xyz; p.x += sin(uTime*.045+aMeta.y*6.)*3.;
        vec2 dir = normalize(p.xz - vec2(0., 10.) + vec2(.01));
        // Near clouds leave first and every cloud picks its own pace.
        float go = clamp(uPart*1.35 - aMeta.z*.35, 0., 1.); go = go*go*(3.-2.*go);
        p.xz += dir*vec2(1.25,1.)*go*150.; p.y += go*14.*(aMeta.y-.3);
        vec4 mv = viewMatrix*vec4(p,1.);
        vec3 look = vec3(viewMatrix[0][2], viewMatrix[1][2], viewMatrix[2][2]);
        vTop = smoothstep(.42,.72,look.y);
        float flip = aMeta.y > .5 ? -1. : 1.;
        mv.xy += position.xy*vec2(aPuff.w, aPuff.w*.5714);
        vUv = vec2(.5+flip*position.x, .5-position.y); vCell = aMeta.x; vShade = aMeta.w;
        vA = (1.-smoothstep(.55,1.,go)) * smoothstep(6.,42.,-mv.z);
        gl_Position = projectionMatrix*mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D uMap; uniform float uShow; varying vec2 vUv; varying float vA, vShade, vTop; flat varying float vCell;
      void main(){
        vec2 q = vec2((vCell+.004+vUv.x*.992)/5., (.004+vUv.y*.992)*.5);
        vec2 gx = dFdx(q), gy = dFdy(q);
        vec4 t = vTop < .01 ? textureGrad(uMap, q, gx, gy) : vTop > .99 ? textureGrad(uMap, q+vec2(0.,.5), gx, gy) : mix(textureGrad(uMap, q, gx, gy), textureGrad(uMap, q+vec2(0.,.5), gx, gy), vTop);
        float a = t.a*vA*uShow; if (a < .004) discard;
        gl_FragColor = vec4(pow(t.rgb, vec3(1.7))*vec3(1.3,1.31,1.32)*vShade, a);
      }`,
  });
