import * as THREE from "three";

/** Shared clock for everything that moves in a shader. */
export const time = { value: 0 };

const NOISE = /* glsl */ `
float h21(vec2 p){ p = fract(p*vec2(123.34, 345.45)); p += dot(p, p+34.345); return fract(p.x*p.y); }
float vn(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(h21(i),h21(i+vec2(1,0)),f.x), mix(h21(i+vec2(0,1)),h21(i+vec2(1,1)),f.x), f.y); }
`;

/** Vertex-coloured matte material with wind sway and fine painted grain. */
export function clay(opts: THREE.MeshStandardMaterialParameters = {}, grain = 0.22) {
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.92, ...opts });
  m.onBeforeCompile = (s) => {
    s.uniforms.uTime = time;
    s.vertexShader = s.vertexShader
      .replace("#include <common>", "#include <common>\nattribute float sway; uniform float uTime; varying vec3 vWP;")
      .replace("#include <begin_vertex>", `#include <begin_vertex>
        mat4 wm = modelMatrix;
        #ifdef USE_INSTANCING
          wm = modelMatrix * instanceMatrix;
        #endif
        vWP = (wm * vec4(transformed, 1.)).xyz;
        float gust = sin(uTime*1.5 + vWP.x*.35 + vWP.z*.25) + .5*sin(uTime*2.7 + vWP.x*.9);
        transformed.x += sway * gust; transformed.z += sway * gust * .5;`);
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vWP;${NOISE}`)
      .replace("#include <color_fragment>", `#include <color_fragment>
        float gr = vn(vWP.xz*7. + vWP.y*5.)*.6 + vn(vWP.xz*19. + vWP.y*11.)*.4;
        diffuseColor.rgb *= 1. + (gr-.5)*${grain.toFixed(2)};`);
  };
  m.customProgramCacheKey = () => `clay${grain}`;
  return m;
}
export const terrainMat = clay({}, 0.34);
export const decoMat = clay({ side: THREE.DoubleSide }, 0.16);
export const pieceMat = clay({ roughness: 0.62 }, 0.1);
export const ghostMat = clay({ roughness: 0.6, transparent: true, opacity: 0.72, depthWrite: true }, 0.05);

export function waterMaterial(coastMap: THREE.Texture, extent: number) {
  const m = new THREE.MeshStandardMaterial({ color: "#2f718f", roughness: 0.24, metalness: 0 });
  m.onBeforeCompile = (s) => {
    s.uniforms.uTime = time;
    s.uniforms.uCoast = { value: coastMap };
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nvarying vec3 vWP;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvWP = (modelMatrix*vec4(transformed,1.)).xyz;");
    s.fragmentShader = s.fragmentShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vWP; uniform float uTime; uniform sampler2D uCoast;${NOISE}
        float waves(vec2 p){ return vn(p*.32+vec2(uTime*.16,uTime*.1)) + .5*vn(p*.8-vec2(uTime*.2,-uTime*.12)) + .22*vn(p*2.1+vec2(uTime*.35,0.)); }`)
      .replace("#include <color_fragment>", `#include <color_fragment>
        vec2 cuv = vWP.xz/${extent.toFixed(1)}+.5;
        float d = (any(lessThan(cuv,vec2(0.)))||any(greaterThan(cuv,vec2(1.)))) ? 40. : texture2D(uCoast,cuv).r*40.;
        float wob = vn(vWP.xz*.5+uTime*.1)*1.6;
        vec3 shallow = vec3(.30,.60,.62), mid = vec3(.11,.36,.46), deep = vec3(.045,.19,.29);
        vec3 col = mix(shallow, mid, smoothstep(2.5, 9., d+wob));
        col = mix(col, deep, smoothstep(8., 34., d+wob));
        float swash = d - 3.1 - wob*.55 - sin(uTime*.55+vWP.x*.12)*.45;
        float foam = smoothstep(.75,.0,abs(swash)) * smoothstep(.3,.62,vn(vWP.xz*2.3+uTime*.12));
        foam += .5*smoothstep(.4,.0,abs(swash-1.9)) * smoothstep(.45,.75,vn(vWP.xz*1.8-uTime*.1));
        diffuseColor.rgb = mix(col, vec3(.93,.95,.94), clamp(foam,0.,.9));`)
      .replace("#include <normal_fragment_maps>", `
        float far = 1.-smoothstep(60., 260., length(vViewPosition));
        float e=.22; float w0=waves(vWP.xz);
        vec2 gw = vec2(waves(vWP.xz+vec2(e,0.))-w0, waves(vWP.xz+vec2(0.,e))-w0)/e * .42 * (0.12+.88*far);
        normal = normalize((viewMatrix*vec4(normalize(vec3(-gw.x,1.,-gw.y)),0.)).xyz);`);
  };
  return m;
}

/** Soft puff sprite: fractal noise carved out of a sphere, lit from above. */
function puffTexture() {
  const n = 256, cv = document.createElement("canvas");
  cv.width = cv.height = n;
  const ctx = cv.getContext("2d")!, img = ctx.createImageData(n, n);
  const h = (x: number, y: number) => { const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return s - Math.floor(s); };
  const vn = (x: number, y: number) => {
    const ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy, u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
    return (h(ix, iy) * (1 - u) + h(ix + 1, iy) * u) * (1 - v) + (h(ix, iy + 1) * (1 - u) + h(ix + 1, iy + 1) * u) * v;
  };
  const f = (x: number, y: number) => { let s = 0, a = 0.5; for (let i = 0; i < 5; i++) { s += a * vn(x, y); x *= 2.1; y *= 2.1; a *= 0.5; } return s; };
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const u = (x / n) * 2 - 1, v = (y / n) * 2 - 1, r = Math.hypot(u, v);
    const d = Math.max(0, 1 - r), a = Math.min(1, Math.max(0, d * 1.75 - (1 - f(u * 3.4 + 9, v * 3.4 + 4)) * 0.8));
    const light = Math.min(1, 0.9 + 0.1 * (-v) + (f(u * 4 + 30, v * 4 - 1.2) - f(u * 4 + 30, v * 4)) * 0.5);
    const i = (y * n + x) * 4;
    img.data[i] = img.data[i + 1] = img.data[i + 2] = 255 * light;
    img.data[i + 3] = 255 * a * a * (3 - 2 * a);
  }
  ctx.putImageData(img, 0, 0);
  return new THREE.CanvasTexture(cv);
}

export const cloudUniforms = { uPart: { value: 0 }, uTime: time };
export const cloudMaterial = () =>
  new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: { ...cloudUniforms, uMap: { value: puffTexture() } },
    vertexShader: /* glsl */ `
      attribute vec4 aPuff; attribute vec2 aMeta; attribute vec2 aHome;
      uniform float uPart, uTime; varying vec2 vUv; varying float vA; varying float vS;
      void main(){
        vec3 p = aPuff.xyz; p.x += sin(uTime*.05+aMeta.y*6.)*2.5;
        vec2 dir = normalize(aHome + vec2(.001, 0.));
        float go = uPart*uPart*(3.-2.*uPart);
        p.xz += dir*vec2(1.5,.5)*go*170.; p.y += go*10.;
        vec4 mv = viewMatrix*vec4(p,1.);
        float a = aMeta.y*6.283, c=cos(a), s=sin(a);
        mv.xy += mat2(c,s,-s,c)*position.xy*aPuff.w;
        vUv = uv; vS = aMeta.x;
        vA = (1.-smoothstep(.7,1.,uPart)) * smoothstep(4.,34.,-mv.z);
        gl_Position = projectionMatrix*mv;
      }`,
    fragmentShader: /* glsl */ `
      uniform sampler2D uMap; varying vec2 vUv; varying float vA; varying float vS;
      void main(){
        vec4 t = texture2D(uMap, vUv);
        vec3 c = mix(vec3(.80,.86,.915), vec3(.995,.995,.99), vS) * mix(.94, 1., t.r);
        gl_FragColor = vec4(c, t.a*vA*.8);
        if (gl_FragColor.a < .004) discard;
        #include <colorspace_fragment>
      }`,
  });
