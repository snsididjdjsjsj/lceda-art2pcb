import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { motion, AnimatePresence } from 'motion/react';
import { Layers, RotateCcw, Sun, Loader2, RefreshCw } from 'lucide-react';
import type { BoardShape, CraftPresetId, LayerUrls, LightingRig } from '../types';

interface PcbViewport3DProps {
  presetId: CraftPresetId;
  shape: BoardShape;
  widthMm: number;
  heightMm: number;
  thicknessMm: number;
  cornerRadiusMm: number;
  layers: LayerUrls;
  hasBack: boolean;
  isRendering: boolean;
  externalFlipSeq: number;
  externalExplodeToggleSeq: number;
  externalTurntableToggleSeq: number;
}

type CameraPreset = 'front' | 'back' | 'iso' | 'edge' | 'explode';

function createRoundedRectShape(w: number, h: number, r: number): THREE.Shape {
  const s = new THREE.Shape();
  const hw = w / 2;
  const hh = h / 2;
  const cr = Math.min(r, hw * 0.45, hh * 0.45);
  s.moveTo(-hw + cr, -hh);
  s.lineTo(hw - cr, -hh);
  s.quadraticCurveTo(hw, -hh, hw, -hh + cr);
  s.lineTo(hw, hh - cr);
  s.quadraticCurveTo(hw, hh, hw - cr, hh);
  s.lineTo(-hw + cr, hh);
  s.quadraticCurveTo(-hw, hh, -hw, hh - cr);
  s.lineTo(-hw, -hh + cr);
  s.quadraticCurveTo(-hw, -hh, -hw + cr, -hh);
  return s;
}

function createContactShadowTexture(): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d')!;
  const grad = ctx.createRadialGradient(size / 2, size / 2, 12, size / 2, size / 2, size / 2);
  grad.addColorStop(0, 'rgba(0, 0, 0, 0.56)');
  grad.addColorStop(0.42, 'rgba(0, 0, 0, 0.24)');
  grad.addColorStop(0.75, 'rgba(0, 0, 0, 0.06)');
  grad.addColorStop(1, 'rgba(0, 0, 0, 0)');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

function loadTextureAsync(
  loader: THREE.TextureLoader,
  url: string | undefined,
  isColor: boolean,
  aniso: number
): Promise<THREE.Texture | null> {
  if (!url) return Promise.resolve(null);
  return new Promise((resolve) => {
    loader.load(
      url,
      (tex) => {
        tex.colorSpace = isColor ? THREE.SRGBColorSpace : THREE.NoColorSpace;
        tex.anisotropy = aniso;
        tex.generateMipmaps = true;
        tex.minFilter = THREE.LinearMipmapLinearFilter;
        resolve(tex);
      },
      undefined,
      () => resolve(null)
    );
  });
}

export const PcbViewport3D: React.FC<PcbViewport3DProps> = ({
  presetId,
  shape,
  widthMm,
  heightMm,
  thicknessMm,
  cornerRadiusMm,
  layers,
  hasBack,
  isRendering,
  externalFlipSeq,
  externalExplodeToggleSeq,
  externalTurntableToggleSeq,
}) => {
  const mountRef = useRef<HTMLDivElement>(null);

  const [exploded, setExploded] = useState(false);
  const [turntable, setTurntable] = useState(false);
  const [lighting, setLighting] = useState<LightingRig>(
    presetId === 'cyber_translucent' ? 'backlit' : 'studio'
  );
  const [backlightPower, setBacklightPower] = useState(85);
  const [cameraTarget, setCameraTarget] = useState<{ preset: CameraPreset; seq: number }>({
    preset: 'iso',
    seq: 0,
  });

  useEffect(() => {
    if (presetId === 'cyber_translucent') {
      setLighting('backlit');
    } else if (lighting === 'backlit') {
      setLighting('studio');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [presetId]);

  useEffect(() => {
    if (externalFlipSeq === 0) return;
    setExploded(false);
    setCameraTarget((prev) => ({
      preset: prev.preset === 'back' ? 'front' : 'back',
      seq: prev.seq + 1,
    }));
  }, [externalFlipSeq]);

  useEffect(() => {
    if (externalExplodeToggleSeq === 0) return;
    setExploded((prev) => {
      const next = !prev;
      setCameraTarget((c) => ({ preset: next ? 'explode' : 'iso', seq: c.seq + 1 }));
      return next;
    });
  }, [externalExplodeToggleSeq]);

  useEffect(() => {
    if (externalTurntableToggleSeq === 0) return;
    setTurntable((v) => !v);
  }, [externalTurntableToggleSeq]);

  const stateRef = useRef({
    exploded,
    turntable,
    lighting,
    backlightPower,
    presetId,
  });
  stateRef.current = { exploded, turntable, lighting, backlightPower, presetId };

  // Persistent WebGL Engine Refs (created ONCE on mount -> ZERO flicker on craft switch!)
  const engineRef = useRef<{
    renderer?: THREE.WebGLRenderer;
    scene?: THREE.Scene;
    camera?: THREE.PerspectiveCamera;
    controls?: OrbitControls;
    rootBoard?: THREE.Group;
    shadowMesh?: THREE.Mesh;
    gridHelper?: THREE.GridHelper;
    camGoal?: { pos: THREE.Vector3; target: THREE.Vector3 } | null;
    frontMat?: THREE.MeshPhysicalMaterial | null;
    backMat?: THREE.MeshPhysicalMaterial | null;
    assembledGroup?: THREE.Group | null;
    explodedGroup?: THREE.Group | null;
    explodePlanes?: { mesh: THREE.Mesh; targetZ: number }[];
    guideLines?: THREE.Line[];
    boardCleanup?: () => void;
    loader?: THREE.TextureLoader;
    maxAniso?: number;
  }>({});

  // Smooth camera preset interpolation
  useEffect(() => {
    const eng = engineRef.current;
    if (!eng.camera || !eng.controls) return;
    const maxDim = Math.max(widthMm, heightMm) / 10;
    const dist = maxDim * 1.5;
    const goal = new THREE.Vector3();
    if (cameraTarget.preset === 'front') {
      goal.set(0, 0.1, dist);
    } else if (cameraTarget.preset === 'back') {
      goal.set(0, 0.1, -dist);
    } else if (cameraTarget.preset === 'edge') {
      goal.set(dist * 0.88, dist * 0.16, dist * 0.34);
    } else if (cameraTarget.preset === 'explode') {
      goal.set(dist * 0.86, dist * 0.46, dist * 0.94);
    } else {
      goal.set(dist * 0.3, dist * 0.22, dist * 0.96);
    }
    eng.camGoal = { pos: goal, target: new THREE.Vector3(0, 0, 0) };
  }, [cameraTarget, widthMm, heightMm]);

  // =========================================================================
  // EFFECT 1: Initialize Persistent WebGL Engine ONCE on Mount (ZERO Teardown)
  // =========================================================================
  useEffect(() => {
    const container = mountRef.current;
    if (!container) return;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#121214');

    const camera = new THREE.PerspectiveCamera(
      32,
      Math.max(1, container.clientWidth) / Math.max(1, container.clientHeight),
      0.1,
      200
    );
    camera.position.set(3.6, 2.6, 14.4);

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: 'high-performance',
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(container.clientWidth, container.clientHeight);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.12;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const pmrem = new THREE.PMREMGenerator(renderer);
    const envTex = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environment = envTex;
    scene.environmentIntensity = 0.9;

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.07;
    controls.minDistance = 4.0;
    controls.maxDistance = 36.0;
    controls.addEventListener('start', () => {
      engineRef.current.camGoal = null;
    });

    const shadowTex = createContactShadowTexture();
    const shadowGeo = new THREE.PlaneGeometry(14, 7);
    const shadowMat = new THREE.MeshBasicMaterial({
      map: shadowTex,
      transparent: true,
      depthWrite: false,
      opacity: 0.85,
    });
    const shadowMesh = new THREE.Mesh(shadowGeo, shadowMat);
    shadowMesh.rotation.x = -Math.PI / 2;
    shadowMesh.position.y = -5.8;
    scene.add(shadowMesh);

    const gridHelper = new THREE.GridHelper(34, 26, 0x222228, 0x18181d);
    gridHelper.position.y = -5.9;
    scene.add(gridHelper);

    const keyLight = new THREE.DirectionalLight(0xffffff, 1.6);
    keyLight.position.set(7, 9, 10);
    scene.add(keyLight);

    const fillLight = new THREE.DirectionalLight(0xe4ebf5, 0.58);
    fillLight.position.set(-8, 4, 6);
    scene.add(fillLight);

    const rimLight = new THREE.DirectionalLight(0xffe6b8, 1.0);
    rimLight.position.set(4, 6, -9);
    scene.add(rimLight);

    const backPointLight = new THREE.PointLight(0xffbe55, 0, 18, 1.6);
    backPointLight.position.set(0, 0, -2.2);
    scene.add(backPointLight);

    const rootBoard = new THREE.Group();
    scene.add(rootBoard);

    const loader = new THREE.TextureLoader();
    const maxAniso = Math.min(16, renderer.capabilities.getMaxAnisotropy());

    engineRef.current = {
      renderer,
      scene,
      camera,
      controls,
      rootBoard,
      shadowMesh,
      gridHelper,
      camGoal: null,
      loader,
      maxAniso,
      explodePlanes: [],
      guideLines: [],
    };

    const ro = new ResizeObserver(() => {
      if (!container) return;
      const cw = Math.max(1, container.clientWidth);
      const ch = Math.max(1, container.clientHeight);
      camera.aspect = cw / ch;
      camera.updateProjectionMatrix();
      renderer.setSize(cw, ch);
    });
    ro.observe(container);

    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      const st = stateRef.current;
      const eng = engineRef.current;

      // Subtle smooth scale settle & optional turntable
      rootBoard.scale.x += (1 - rootBoard.scale.x) * 0.14;
      rootBoard.scale.y += (1 - rootBoard.scale.y) * 0.14;
      rootBoard.scale.z += (1 - rootBoard.scale.z) * 0.14;
      if (st.turntable) {
        rootBoard.rotation.y += 0.0045;
      } else {
        rootBoard.rotation.y += (0 - rootBoard.rotation.y) * 0.08;
      }

      if (st.lighting === 'studio') {
        keyLight.intensity = 1.62;
        keyLight.color.setHex(0xffffff);
        rimLight.intensity = 0.88;
        rimLight.color.setHex(0xfff1d6);
        fillLight.intensity = 0.65;
        scene.environmentIntensity = 0.92;
        backPointLight.intensity = 0;
      } else if (st.lighting === 'gallery') {
        keyLight.intensity = 2.1;
        keyLight.color.setHex(0xfff2dc);
        rimLight.intensity = 1.7;
        rimLight.color.setHex(0xffd27d);
        fillLight.intensity = 0.28;
        scene.environmentIntensity = 0.62;
        backPointLight.intensity = 0;
      } else {
        keyLight.intensity = 0.55;
        keyLight.color.setHex(0xdbe4f0);
        rimLight.intensity = 0.5;
        fillLight.intensity = 0.25;
        scene.environmentIntensity = 0.35;
        backPointLight.intensity = (st.backlightPower / 100) * 8.5;
      }

      const emissivePower =
        st.presetId === 'cyber_translucent' ? (st.backlightPower / 100) * 1.9 : 0.0;
      if (eng.frontMat) eng.frontMat.emissiveIntensity = emissivePower;
      if (eng.backMat) eng.backMat.emissiveIntensity = emissivePower * 0.85;

      if (eng.assembledGroup) eng.assembledGroup.visible = !st.exploded;
      if (eng.explodedGroup) eng.explodedGroup.visible = st.exploded;
      if (eng.explodePlanes) {
        for (const ep of eng.explodePlanes) {
          const goalZ = st.exploded ? ep.targetZ : 0;
          ep.mesh.position.z += (goalZ - ep.mesh.position.z) * 0.12;
        }
      }
      if (eng.guideLines) {
        for (const l of eng.guideLines) l.visible = st.exploded;
      }

      if (eng.camGoal) {
        camera.position.lerp(eng.camGoal.pos, 0.11);
        controls.target.lerp(eng.camGoal.target, 0.11);
        if (camera.position.distanceTo(eng.camGoal.pos) < 0.04) {
          eng.camGoal = null;
        }
      }

      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      engineRef.current.boardCleanup?.();
      controls.dispose();
      shadowGeo.dispose();
      shadowMat.dispose();
      shadowTex.dispose();
      envTex.dispose();
      pmrem.dispose();
      renderer.dispose();
    };
  }, []);

  // =========================================================================
  // EFFECT 2: Atomic Zero-Flicker Texture & Mesh Swap (Preserves Camera/Orbit!)
  // =========================================================================
  useEffect(() => {
    const eng = engineRef.current;
    if (!eng.rootBoard || !eng.loader) return;

    let cancelled = false;
    const loader = eng.loader;
    const aniso = eng.maxAniso ?? 8;

    const wUnits = widthMm / 10;
    const hUnits = heightMm / 10;
    const tUnits = Math.max(0.08, thicknessMm / 10);
    const radiusUnits = Math.max(0.03, cornerRadiusMm / 10);

    // Preload ALL needed textures off-thread BEFORE swapping the visible board -> ZERO black blink!
    Promise.all([
      loadTextureAsync(loader, layers.front_cutout, true, aniso),
      loadTextureAsync(loader, layers.front_metalness, false, aniso),
      loadTextureAsync(loader, layers.front_roughness, false, aniso),
      loadTextureAsync(loader, layers.front_bump, false, aniso),
      loadTextureAsync(loader, layers.front_emissive, true, aniso),
      loadTextureAsync(loader, layers.back_cutout, true, aniso),
      loadTextureAsync(loader, layers.back_metalness, false, aniso),
      loadTextureAsync(loader, layers.back_roughness, false, aniso),
      loadTextureAsync(loader, layers.back_bump, false, aniso),
      loadTextureAsync(loader, layers.back_emissive, true, aniso),
      loadTextureAsync(loader, layers.front_silk, true, aniso),
      loadTextureAsync(loader, layers.front_gold, true, aniso),
      loadTextureAsync(loader, layers.front_substrate, true, aniso),
      loadTextureAsync(loader, layers.back_gold, true, aniso),
      loadTextureAsync(loader, layers.back_silk, true, aniso),
    ]).then(
      ([
        frontAlbedo,
        frontMetal,
        frontRough,
        frontBump,
        frontEmissive,
        backAlbedo,
        backMetal,
        backRough,
        backBump,
        backEmissive,
        frontSilkTex,
        frontGoldTex,
        frontSubTex,
        backGoldTex,
        backSilkTex,
      ]) => {
        const allTex = [
          frontAlbedo,
          frontMetal,
          frontRough,
          frontBump,
          frontEmissive,
          backAlbedo,
          backMetal,
          backRough,
          backBump,
          backEmissive,
          frontSilkTex,
          frontGoldTex,
          frontSubTex,
          backGoldTex,
          backSilkTex,
        ].filter(Boolean) as THREE.Texture[];

        if (cancelled || !eng.rootBoard) {
          allTex.forEach((t) => t.dispose());
          return;
        }

        // Update shadow & floor elevation smoothly to match new board height (portrait vs landscape!)
        if (eng.shadowMesh) {
          eng.shadowMesh.position.y = -hUnits * 0.58;
          eng.shadowMesh.scale.set((wUnits * 1.5) / 14, (wUnits * 0.72) / 7, 1);
        }
        if (eng.gridHelper) {
          eng.gridHelper.position.y = -hUnits * 0.59;
        }

        const isWhite = presetId === 'white_color_silk';
        const planeGeo = new THREE.PlaneGeometry(wUnits, hUnits);
        const disposables: (THREE.BufferGeometry | THREE.Material)[] = [planeGeo];

        const nextAssembled = new THREE.Group();

        const frontMat = new THREE.MeshPhysicalMaterial({
          map: frontAlbedo,
          metalnessMap: frontMetal,
          metalness: frontMetal ? 1.0 : 0.12,
          roughnessMap: frontRough,
          roughness: frontRough ? 1.0 : 0.52,
          bumpMap: frontBump,
          bumpScale: 0.022,
          emissive: new THREE.Color(0xffbd4a),
          emissiveMap: frontEmissive,
          emissiveIntensity: presetId === 'cyber_translucent' ? 1.4 : 0.0,
          clearcoat: 0.18,
          clearcoatRoughness: 0.34,
          transparent: true,
          alphaTest: 0.35,
          side: THREE.FrontSide,
        });
        disposables.push(frontMat);

        const frontMesh = new THREE.Mesh(planeGeo, frontMat);
        frontMesh.position.z = tUnits / 2 + 0.012;
        nextAssembled.add(frontMesh);

        const backMat = new THREE.MeshPhysicalMaterial({
          color: backAlbedo ? 0xffffff : isWhite ? 0xf0f1f4 : 0x15161a,
          map: backAlbedo,
          metalnessMap: backMetal,
          metalness: backMetal ? 1.0 : 0.06,
          roughnessMap: backRough,
          roughness: backRough ? 1.0 : isWhite ? 0.56 : 0.72,
          bumpMap: backBump,
          bumpScale: 0.02,
          emissive: new THREE.Color(0xffbd4a),
          emissiveMap: backEmissive,
          emissiveIntensity: presetId === 'cyber_translucent' ? 1.2 : 0.0,
          clearcoat: 0.15,
          clearcoatRoughness: 0.38,
          transparent: Boolean(backAlbedo || shape === 'contour'),
          alphaMap: !backAlbedo && shape === 'contour' ? frontAlbedo : null,
          alphaTest: 0.35,
          side: THREE.FrontSide,
        });
        disposables.push(backMat);

        const backMesh = new THREE.Mesh(planeGeo, backMat);
        backMesh.rotation.y = Math.PI;
        backMesh.position.z = -(tUnits / 2 + 0.012);
        nextAssembled.add(backMesh);

        if (shape === 'rounded_rect') {
          const bevel = Math.min(0.014, tUnits * 0.14);
          const coreShape = createRoundedRectShape(
            wUnits - bevel * 2.1,
            hUnits - bevel * 2.1,
            Math.max(0.02, radiusUnits - bevel)
          );
          const extrudeGeo = new THREE.ExtrudeGeometry(coreShape, {
            depth: Math.max(0.02, tUnits - bevel * 2),
            bevelEnabled: true,
            bevelThickness: bevel,
            bevelSize: bevel,
            bevelSegments: 3,
            curveSegments: 24,
          });
          extrudeGeo.translate(0, 0, -(tUnits - bevel * 2) / 2);
          const coreEdgeMat = new THREE.MeshStandardMaterial({
            color: isWhite ? 0xdcdad0 : 0x3f3b2a,
            roughness: 0.52,
            metalness: 0.2,
          });
          nextAssembled.add(new THREE.Mesh(extrudeGeo, coreEdgeMat));
          disposables.push(extrudeGeo, coreEdgeMat);
        } else if (frontAlbedo) {
          const sliceCount = 8;
          const edgeMat = new THREE.MeshStandardMaterial({
            color: isWhite ? 0xdcd9ce : 0x423e2d,
            map: frontAlbedo,
            transparent: true,
            alphaTest: 0.4,
            roughness: 0.62,
            metalness: 0.12,
            side: THREE.DoubleSide,
          });
          disposables.push(edgeMat);
          for (let i = 0; i < sliceCount; i++) {
            const frac = (i + 0.5) / sliceCount - 0.5;
            const slice = new THREE.Mesh(planeGeo, edgeMat);
            slice.position.z = frac * tUnits;
            nextAssembled.add(slice);
          }
        }

        const nextExploded = new THREE.Group();
        const explodeSpecs: {
          tex: THREE.Texture | null;
          targetZ: number;
          metal?: boolean;
          flip?: boolean;
        }[] = [
          { tex: frontSilkTex, targetZ: 2.5 },
          { tex: frontGoldTex, targetZ: 1.25, metal: true },
          { tex: frontSubTex, targetZ: 0.0 },
          { tex: backGoldTex, targetZ: -1.25, metal: true, flip: true },
          { tex: backSilkTex, targetZ: -2.5, flip: true },
        ];

        const nextPlanes: { mesh: THREE.Mesh; targetZ: number }[] = [];
        let minExpZ = 0;
        let maxExpZ = 0;
        for (const sp of explodeSpecs) {
          if (!sp.tex) continue;
          minExpZ = Math.min(minExpZ, sp.targetZ);
          maxExpZ = Math.max(maxExpZ, sp.targetZ);
          const mat = new THREE.MeshPhysicalMaterial({
            map: sp.tex,
            transparent: true,
            alphaTest: 0.08,
            side: THREE.DoubleSide,
            metalness: sp.metal ? 0.9 : 0.05,
            roughness: sp.metal ? 0.22 : 0.62,
            emissive:
              sp.metal && presetId === 'cyber_translucent'
                ? new THREE.Color(0xffbe55)
                : new THREE.Color(0x000000),
            emissiveIntensity: sp.metal && presetId === 'cyber_translucent' ? 0.9 : 0,
          });
          disposables.push(mat);
          const m = new THREE.Mesh(planeGeo, mat);
          if (sp.flip) m.rotation.y = Math.PI;
          if (stateRef.current.exploded) m.position.z = sp.targetZ;
          nextExploded.add(m);
          nextPlanes.push({ mesh: m, targetZ: sp.targetZ });
        }

        const guideMat = new THREE.LineBasicMaterial({
          color: 0x4b4b56,
          transparent: true,
          opacity: 0.55,
        });
        disposables.push(guideMat);
        const nextGuides: THREE.Line[] = [];
        const gx = wUnits * 0.485;
        const gy = hUnits * 0.485;
        for (const [cx, cy] of [
          [-gx, -gy],
          [gx, -gy],
          [gx, gy],
          [-gx, gy],
        ]) {
          const lGeo = new THREE.BufferGeometry().setFromPoints([
            new THREE.Vector3(cx, cy, minExpZ),
            new THREE.Vector3(cx, cy, maxExpZ),
          ]);
          disposables.push(lGeo);
          const line = new THREE.Line(lGeo, guideMat);
          line.visible = stateRef.current.exploded;
          nextExploded.add(line);
          nextGuides.push(line);
        }

        nextAssembled.visible = !stateRef.current.exploded;
        nextExploded.visible = stateRef.current.exploded;

        // Atomically swap new board into rootBoard and dispose previous one
        eng.boardCleanup?.();
        eng.rootBoard.add(nextAssembled);
        eng.rootBoard.add(nextExploded);
        eng.rootBoard.scale.set(0.985, 0.985, 0.985);

        eng.frontMat = frontMat;
        eng.backMat = backMat;
        eng.assembledGroup = nextAssembled;
        eng.explodedGroup = nextExploded;
        eng.explodePlanes = nextPlanes;
        eng.guideLines = nextGuides;
        eng.boardCleanup = () => {
          eng.rootBoard?.remove(nextAssembled);
          eng.rootBoard?.remove(nextExploded);
          disposables.forEach((d) => d.dispose());
          allTex.forEach((t) => t.dispose());
        };
      }
    );

    return () => {
      cancelled = true;
    };
  }, [
    widthMm,
    heightMm,
    thicknessMm,
    cornerRadiusMm,
    shape,
    presetId,
    layers.front_cutout,
    layers.front_metalness,
    layers.front_roughness,
    layers.front_bump,
    layers.front_emissive,
    layers.back_cutout,
    layers.back_metalness,
    layers.back_roughness,
    layers.back_bump,
    layers.back_emissive,
    layers.front_silk,
    layers.front_gold,
    layers.front_substrate,
    layers.back_gold,
    layers.back_silk,
  ]);

  return (
    <div
      onDoubleClick={() => {
        setExploded(false);
        setCameraTarget((prev) => ({ preset: 'iso', seq: prev.seq + 1 }));
      }}
      className="relative flex flex-1 overflow-hidden bg-[#121214] select-none"
    >
      <div ref={mountRef} className="h-full w-full cursor-grab active:cursor-grabbing" />

      {/* Single understated bottom control capsule (strictly nowrap!) */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.24, ease: [0.16, 1, 0.3, 1] }}
        className="absolute bottom-5 left-1/2 flex max-w-[94%] -translate-x-1/2 items-center gap-1 overflow-x-auto rounded-xl border border-[#2E2E36] bg-[#18181C]/92 px-2 py-1.5 whitespace-nowrap shadow-[0_12px_36px_rgba(0,0,0,0.55)] backdrop-blur-md"
      >
        {(
          [
            { id: 'front', label: '正面' },
            { id: 'back', label: hasBack ? '背面' : '背面' },
            { id: 'iso', label: '透视' },
            { id: 'edge', label: '切边' },
          ] as const
        ).map((cam) => {
          const active = !exploded && cameraTarget.preset === cam.id;
          return (
            <button
              key={cam.id}
              type="button"
              onClick={() => {
                setExploded(false);
                setCameraTarget((prev) => ({ preset: cam.id, seq: prev.seq + 1 }));
              }}
              className={`shrink-0 cursor-pointer rounded-lg px-3 py-1.5 text-[13px] whitespace-nowrap transition-colors ${
                active
                  ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
                  : 'text-[#A1A1AA] hover:bg-[#23232A] hover:text-[#F2F2F5]'
              }`}
            >
              {cam.label}
            </button>
          );
        })}

        <div className="mx-1 h-4 w-px shrink-0 bg-[#2E2E36]" />

        <button
          type="button"
          onClick={() => {
            const next = !exploded;
            setExploded(next);
            setCameraTarget((prev) => ({
              preset: next ? 'explode' : 'iso',
              seq: prev.seq + 1,
            }));
          }}
          className={`flex shrink-0 cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-medium whitespace-nowrap transition-colors ${
            exploded
              ? 'bg-[#F2F2F5] text-[#141416]'
              : 'text-[#A1A1AA] hover:bg-[#23232A] hover:text-[#F2F2F5]'
          }`}
        >
          <Layers className="h-3.5 w-3.5" />
          <span>{exploded ? '收合' : '分层爆破'}</span>
        </button>

        <button
          type="button"
          onClick={() => setTurntable((v) => !v)}
          title="缓慢展台自转 (R)"
          className={`flex shrink-0 cursor-pointer items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[13px] whitespace-nowrap transition-colors ${
            turntable
              ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
              : 'text-[#8E8E98] hover:bg-[#23232A] hover:text-[#F2F2F5]'
          }`}
        >
          <RefreshCw className={`h-3.5 w-3.5 ${turntable ? 'animate-spin' : ''}`} />
          <span>展示</span>
        </button>

        <div className="mx-1 h-4 w-px shrink-0 bg-[#2E2E36]" />

        {(
          [
            { id: 'studio', label: '柔光' },
            { id: 'gallery', label: '侧光' },
            { id: 'backlit', label: '背光' },
          ] as const
        ).map((rig) => (
          <button
            key={rig.id}
            type="button"
            onClick={() => setLighting(rig.id)}
            className={`shrink-0 cursor-pointer rounded-lg px-2.5 py-1.5 text-[13px] whitespace-nowrap transition-colors ${
              lighting === rig.id
                ? 'bg-[#2C2C34] font-medium text-[#F2F2F5]'
                : 'text-[#8E8E98] hover:text-[#D4D4DC]'
            }`}
          >
            {rig.label}
          </button>
        ))}

        <AnimatePresence>
          {(presetId === 'cyber_translucent' || lighting === 'backlit') && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 'auto', opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              className="flex shrink-0 items-center gap-2 overflow-hidden pl-2"
            >
              <Sun className="h-3.5 w-3.5 shrink-0 text-[#D4D4DC]" />
              <input
                type="range"
                min={0}
                max={100}
                value={backlightPower}
                onChange={(e) => setBacklightPower(Number(e.target.value))}
                aria-label="背光亮度"
                className="studio-range w-16"
              />
            </motion.div>
          )}
        </AnimatePresence>

        <button
          type="button"
          onClick={() => {
            setExploded(false);
            setTurntable(false);
            setCameraTarget((prev) => ({ preset: 'iso', seq: prev.seq + 1 }));
          }}
          title="重置视角（或双击画布）"
          className="ml-0.5 shrink-0 cursor-pointer rounded-lg p-1.5 text-[#8E8E98] hover:bg-[#23232A] hover:text-[#F2F2F5]"
        >
          <RotateCcw className="h-3.5 w-3.5" />
        </button>
      </motion.div>

      {/* Subtle corner computing indicator (never blacks out the board while switching crafts!) */}
      <AnimatePresence>
        {isRendering && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.14 }}
            className="pointer-events-none absolute top-4 left-1/2 z-30 flex -translate-x-1/2 items-center gap-2 rounded-full border border-[#34343E] bg-[#18181C]/92 px-3.5 py-1.5 text-[13px] text-[#E4E4EA] shadow-lg backdrop-blur-md"
          >
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[#F2F2F5]" />
            <span>正在切换工艺并重算矢量...</span>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};
