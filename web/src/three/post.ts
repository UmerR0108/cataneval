/** Everything between the 3D render and the screen: contact shading, miniature blur, tone mapping and grade, in few passes. */
import * as THREE from "three";
import { FullScreenQuad } from "three/examples/jsm/postprocessing/Pass.js";

const VERT = "varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }";
const mat = (fragmentShader: string, uniforms: Record<string, { value: unknown }>) => new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader, uniforms, depthTest: false, depthWrite: false, toneMapped: false });
const u = <T,>(value: T) => ({ value });
const DEPTH = /* glsl */ `
  uniform sampler2D tDepth; uniform vec2 uNF;
  float viewZ(vec2 p){ float d = textureLod(tDepth, p, 0.).x; return uNF.x*uNF.y/(uNF.y - d*(uNF.y-uNF.x)); }`;

const COC = /* glsl */ `
  float coc(float z){ return uLook.y*clamp(max(smoothstep(.28, 2.4, (z-uLook.x)/uLook.x), .8*smoothstep(.3, .75, (uLook.x-z)/uLook.x)), 0., 1.); }`;

/** What the camera is focused on; the rig writes these every frame. */
export const look = { focus: 100, blur: 0, mist: 0, ao: 1 };
export const quality = { scale: 1, samples: 4, ao: true, blur: true };
/** Milliseconds between refreshes of this display, and recent frame times in motion. */
export const beat = { refresh: 1000 / 60, recent: [] as number[] };
export const median = (a: number[]) => [...a].sort((x, y) => x - y)[a.length >> 1];
/** Called between moves: if frames have been running long, trade a little resolution for smoothness. */
export function settleQuality() {
  const r = beat.recent.splice(0);
  if (r.length > 40 && median(r) > beat.refresh * 1.45 && quality.scale > 0.55) quality.scale = Math.max(0.55, quality.scale * 0.86);
}

export class Pipeline {
  private scene!: THREE.WebGLRenderTarget; private ao: THREE.WebGLRenderTarget[] = []; private soft: THREE.WebGLRenderTarget[] = [];
  private probe = new THREE.WebGLRenderTarget(4, 4, { depthBuffer: false });
  private quad = new FullScreenQuad();
  private key = ""; private size = new THREE.Vector2();
  private aoMat = mat(/* glsl */ `
    varying vec2 vUv; uniform vec4 uProj; uniform vec2 uRes; uniform float uRadius;${DEPTH}
    vec3 at(vec2 p){ float z = viewZ(p); return vec3((p*2.-1.+uProj.zw)*z/uProj.xy, -z); }
    void main(){
      float z = viewZ(vUv);
      if (z > uNF.y*.98) { gl_FragColor = vec4(1., z, 0., 1.); return; }
      vec3 P = at(vUv); vec2 e = 1./uRes;
      vec3 r = at(vUv+vec2(e.x,0.))-P, l = P-at(vUv-vec2(e.x,0.)), t = at(vUv+vec2(0.,e.y))-P, b = P-at(vUv-vec2(0.,e.y));
      vec3 N = normalize(cross(abs(r.z)<abs(l.z)?r:l, abs(t.z)<abs(b.z)?t:b));
      float px = clamp(uRadius*uProj.y*.5*uRes.y/z, 3., 72.), sum = 0.;
      float turn = fract(52.9829189*fract(dot(gl_FragCoord.xy, vec2(.06711056,.00583715))))*6.2831;
      const int COUNT = 11;
      for (int i = 0; i < COUNT; i++) {
        float k = (float(i)+.5)/float(COUNT), a = turn + k*6.2831*3.;
        vec3 v = at(vUv + vec2(cos(a),sin(a))*k*px*e) - P; float vv = dot(v,v), f = max(0., uRadius*uRadius-vv);
        sum += f*f*f*max(0., (dot(v,N)-.012*z*.12)/(vv+.02));
      }
      float r6 = pow(uRadius, 6.);
      gl_FragColor = vec4(max(0., 1. - sum*3.1*uRadius/(r6*float(COUNT))), z, 0., 1.);
    }`, { tDepth: u(null), uNF: u(new THREE.Vector2()), uProj: u(new THREE.Vector4()), uRes: u(new THREE.Vector2()), uRadius: u(1.5) });
  private aoBlur = mat(/* glsl */ `
    varying vec2 vUv; uniform sampler2D tMap; uniform vec2 uDir;
    void main(){ vec2 c = texture2D(tMap, vUv).xy; float s = c.x, w = 1.;
      for (int i = -3; i <= 3; i++) { if (i == 0) continue; vec2 q = texture2D(tMap, vUv+uDir*float(i)).xy; float k = exp(-float(i*i)*.12)*max(0., 1.-abs(q.y-c.y)/(.02*c.y+.15)); s += q.x*k; w += k; }
      gl_FragColor = vec4(s/w, c.y, 0., 1.); }`, { tMap: u(null), uDir: u(new THREE.Vector2()) });
  private down = mat(/* glsl */ `
    varying vec2 vUv; uniform sampler2D tMap; uniform vec2 uDir; uniform vec4 uLook;${DEPTH}${COC}
    void main(){ vec4 s = vec4(0.); for (float y = -.5; y < 1.; y++) for (float x = -.5; x < 1.; x++) { vec2 p = vUv+uDir*vec2(x,y); float k = coc(viewZ(p))+.004; s += vec4(min(texture2D(tMap, p).rgb, vec3(4.))*k, k); } gl_FragColor = s*.25; }`, { tMap: u(null), uDir: u(new THREE.Vector2()), uLook: u(new THREE.Vector4()), tDepth: u(null), uNF: u(new THREE.Vector2()) });
  private gauss = mat(/* glsl */ `
    varying vec2 vUv; uniform sampler2D tMap; uniform vec2 uDir;
    void main(){ vec4 s = texture2D(tMap, vUv)*.1964;
      s += (texture2D(tMap, vUv+uDir*1.4118) + texture2D(tMap, vUv-uDir*1.4118))*.2969;
      s += (texture2D(tMap, vUv+uDir*3.2941) + texture2D(tMap, vUv-uDir*3.2941))*.1049; gl_FragColor = s; }`, { tMap: u(null), uDir: u(new THREE.Vector2()) });
  private final = mat(/* glsl */ `
    varying vec2 vUv; uniform sampler2D tMap, tAO, tSoft; uniform vec2 uPx; uniform vec4 uLook; uniform float uAO;${DEPTH}${COC}
    vec3 tone(vec3 c){ // Filmic shoulder on brightness, colour kept.
      c *= 1.04; vec3 f = (c*(2.51*c+.03))/(c*(2.43*c+.59)+.14);
      float l = dot(c, vec3(.2126,.7152,.0722)), k = (l*(2.51*l+.03))/(l*(2.43*l+.59)+.14);
      return clamp(mix(c*(k/max(l,1e-4)), f, .55), 0., 1.); }
    void main(){
      vec3 c = texture2D(tMap, vUv).rgb;
      float z = viewZ(vUv), far = smoothstep(uNF.y*.55, uNF.y*.9, z);
      float k = coc(z);
      // A touch of sharpening where the picture is in focus.
      vec3 n = texture2D(tMap, vUv+vec2(uPx.x,0.)).rgb + texture2D(tMap, vUv-vec2(uPx.x,0.)).rgb + texture2D(tMap, vUv+vec2(0.,uPx.y)).rgb + texture2D(tMap, vUv-vec2(0.,uPx.y)).rgb;
      c = clamp(c + (c - n*.25)*.22*(1.-k), min(c, n*.25)*.9, max(c, n*.25)*1.15);
      float ao = mix(1., texture2D(tAO, vUv).r, uAO*(1.-far)*(1.-smoothstep(90.,260.,z)));
      c *= mix(vec3(.16,.15,.2), vec3(1.), ao);
      vec4 soft = texture2D(tSoft, vUv); c = mix(c, soft.rgb/max(soft.a,1e-3)*mix(1., ao, .5), smoothstep(0., .45, k));
      c = mix(c, vec3(.80,.86,.91), uLook.z);
      c = tone(c);
      // Grade: warm lights, cool shadows, gentle contrast, a little more colour.
      float l = dot(c, vec3(.2126,.7152,.0722));
      c = mix(vec3(l), c, .9);
      c *= mix(vec3(.965,.985,1.05), vec3(1.022,1.004,.97), smoothstep(.02,.5,l));
      vec2 v = vUv-.5; c *= 1. - dot(v,v)*.3*uLook.w;
      c = mix(c*12.92, 1.055*pow(max(c,vec3(0.)), vec3(1./2.4))-.055, step(.0031308, c));
      c += (fract(52.9829189*fract(dot(gl_FragCoord.xy, vec2(.06711056,.00583715))))-.5)/255.;
      gl_FragColor = vec4(c, 1.);
    }`, { tMap: u(null), tAO: u(null), tSoft: u(null), tDepth: u(null), uNF: u(new THREE.Vector2()), uPx: u(new THREE.Vector2()), uLook: u(new THREE.Vector4()), uAO: u(1) });

  constructor(private gl: THREE.WebGLRenderer) {}

  private resize(w: number, h: number) {
    const key = `${w}x${h}x${quality.samples}`;
    if (key === this.key) return;
    this.key = key;
    this.dispose();
    const depth = new THREE.DepthTexture(w, h, THREE.UnsignedIntType);
    this.scene = new THREE.WebGLRenderTarget(w, h, { type: THREE.UnsignedInt101111Type, format: THREE.RGBFormat, samples: quality.samples, depthTexture: depth });
    const hw = Math.ceil(w / 2), hh = Math.ceil(h / 2), qw = Math.ceil(w / 4), qh = Math.ceil(h / 4);
    this.ao = [0, 1].map(() => new THREE.WebGLRenderTarget(hw, hh, { type: THREE.HalfFloatType, format: THREE.RGFormat, depthBuffer: false }));
    this.soft = [0, 1].map(() => new THREE.WebGLRenderTarget(qw, qh, { type: THREE.HalfFloatType, depthBuffer: false }));
  }
  private pass(m: THREE.ShaderMaterial, to: THREE.WebGLRenderTarget | null) { this.gl.setRenderTarget(to); this.quad.material = m; this.quad.render(this.gl); }

  render(scene: THREE.Scene, cam: THREE.PerspectiveCamera, show = true) {
    const gl = this.gl, size = gl.getDrawingBufferSize(this.size), w = Math.max(2, Math.round(size.x * quality.scale)), h = Math.max(2, Math.round(size.y * quality.scale));
    this.resize(w, h);
    gl.setRenderTarget(this.scene); gl.render(scene, cam);
    const depth = this.scene.depthTexture, nf = [cam.near, cam.far] as const, pm = cam.projectionMatrix.elements;
    const wantAO = quality.ao && look.ao > 0.01, wantBlur = quality.blur && look.blur > 0.01;
    if (wantAO) {
      const a = this.aoMat.uniforms;
      a.tDepth.value = depth; a.uNF.value.set(...nf); a.uProj.value.set(pm[0], pm[5], pm[8], pm[9]); a.uRes.value.set(this.ao[0].width, this.ao[0].height);
      this.pass(this.aoMat, this.ao[0]);
      const b = this.aoBlur.uniforms;
      b.tMap.value = this.ao[0].texture; b.uDir.value.set(1 / this.ao[0].width, 0); this.pass(this.aoBlur, this.ao[1]);
      b.tMap.value = this.ao[1].texture; b.uDir.value.set(0, 1 / this.ao[0].height); this.pass(this.aoBlur, this.ao[0]);
    }
    if (wantBlur) {
      const [s0, s1] = this.soft, g = this.gauss.uniforms;
      const d = this.down.uniforms; d.tDepth.value = depth; d.uNF.value.set(...nf); d.uLook.value.set(look.focus, look.blur, 0, 0);
      this.down.uniforms.tMap.value = this.scene.texture; this.down.uniforms.uDir.value.set(2 / w, 2 / h); this.pass(this.down, s0);
      for (const r of [1, 1.9]) {
        g.tMap.value = s0.texture; g.uDir.value.set(r / s0.width, 0); this.pass(this.gauss, s1);
        g.tMap.value = s1.texture; g.uDir.value.set(0, r / s0.height); this.pass(this.gauss, s0);
      }
    }
    const f = this.final.uniforms;
    f.tMap.value = this.scene.texture; f.tAO.value = this.ao[0].texture; f.tSoft.value = this.soft[0].texture; f.tDepth.value = depth;
    f.uNF.value.set(...nf); f.uPx.value.set(1 / w, 1 / h); f.uAO.value = wantAO ? look.ao : 0;
    f.uLook.value.set(look.focus, wantBlur ? look.blur : 0, look.mist, look.ao);
    this.pass(this.final, show ? null : this.probe);
    gl.setRenderTarget(null);
  }
  /** Blocks until the GPU has finished, for timing. */
  finish() { this.gl.readRenderTargetPixels(this.probe, 0, 0, 1, 1, new Uint8Array(4)); }
  dispose() {
    this.scene?.depthTexture?.dispose(); this.scene?.dispose();
    for (const t of [...this.ao, ...this.soft]) t.dispose();
  }
}
