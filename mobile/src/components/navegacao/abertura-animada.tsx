/**
 * Abertura do app com a marca, sempre no CENTRO da tela e sobre fundo escuro próprio.
 *
 * Tudo é posicionado com conta explícita (largura/altura da janela), sem depender de
 * flex para centralizar filhos absolutos — no Yoga novo um filho absoluto sem top/left
 * cai no canto superior esquerdo, que era o defeito antigo. O fundo é opaco (#0A0A0A
 * com brilho laranja) até a saída, então o símbolo branco nunca fica sobre fundo claro.
 *
 *   1. o quadro escuro com o símbolo cresce com mola, com um brilho laranja atrás;
 *   2. dois anéis laranja pulsam saindo do quadro;
 *   3. o nome "Rede Confiança" e a linha "Portal do colaborador" sobem por baixo,
 *      com uma barrinha de carregamento correndo;
 *   4. com a sessão conferida (e o tempo mínimo), o quadro dá um zoom e tudo esmaece
 *      revelando a tela de baixo.
 * Com "reduzir movimento" ligado, vira só um esmaecer rápido.
 */
import { Image } from 'expo-image';
import { LinearGradient } from 'expo-linear-gradient';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { StyleSheet, useWindowDimensions, View } from 'react-native';
import Animated, {
  Easing,
  Extrapolation,
  interpolate,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSequence,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';

const QUADRO = 120;
const SIMBOLO = 64; // largura do símbolo dentro do quadro
const PROPORCAO = 464 / 440; // altura / largura do logo-simbolo.png
const BRILHO = 340;
const BARRA = 120;

export function AberturaAnimada({ pronto, aoSair, aoTerminar }: { pronto: boolean; aoSair: () => void; aoTerminar: () => void }) {
  const reduzido = useReducedMotion();
  const janela = useWindowDimensions();
  // O tamanho real do quadro (onLayout): no Android de ponta a ponta a janela não conta a barra de navegação.
  const [medida, setMedida] = useState<{ width: number; height: number } | null>(null);
  const width = medida?.width ?? janela.width;
  const height = medida?.height ?? janela.height;
  const entrada = useSharedValue(0);
  const anel1 = useSharedValue(0);
  const anel2 = useSharedValue(0);
  const nome = useSharedValue(0);
  const carga = useSharedValue(0);
  const saida = useSharedValue(0);
  const [tempoMinimo, setTempoMinimo] = useState(false);

  useEffect(() => {
    if (reduzido) {
      entrada.set(1);
      nome.set(withTiming(1, { duration: 200 }));
    } else {
      entrada.set(withDelay(80, withSpring(1, { damping: 13, stiffness: 110, mass: 0.9 })));
      const pulso = withRepeat(withTiming(1, { duration: 1400, easing: Easing.out(Easing.cubic) }), -1, false);
      anel1.set(withDelay(380, pulso));
      anel2.set(withDelay(1080, withRepeat(withTiming(1, { duration: 1400, easing: Easing.out(Easing.cubic) }), -1, false)));
      nome.set(withDelay(420, withTiming(1, { duration: 620, easing: Easing.out(Easing.cubic) })));
      carga.set(withDelay(700, withRepeat(withSequence(withTiming(1, { duration: 900, easing: Easing.inOut(Easing.quad) }), withTiming(0, { duration: 0 })), -1, false)));
    }
    const t = setTimeout(() => setTempoMinimo(true), reduzido ? 350 : 1500);
    return () => clearTimeout(t);
  }, [reduzido, entrada, anel1, anel2, nome, carga]);

  useEffect(() => {
    if (!pronto || !tempoMinimo) return;
    aoSair();
    saida.set(withTiming(1, { duration: reduzido ? 220 : 620, easing: Easing.inOut(Easing.cubic) }));
    const t = setTimeout(aoTerminar, reduzido ? 240 : 640);
    return () => clearTimeout(t);
  }, [pronto, tempoMinimo, reduzido, saida, aoSair, aoTerminar]);

  // Posições absolutas calculadas: o centro da tela, um pouco acima do meio para caber o nome.
  const cx = width / 2;
  const cy = height / 2 - 30;
  const naPosicao = (lado: number) => ({ position: 'absolute' as const, left: cx - lado / 2, top: cy - lado / 2, width: lado, height: lado });

  const fundo = useAnimatedStyle(() => ({ opacity: interpolate(saida.get(), [0.35, 1], [1, 0], Extrapolation.CLAMP) }));
  const brilho = useAnimatedStyle(() => ({
    opacity: interpolate(entrada.get(), [0, 1], [0, 0.9], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(entrada.get(), [0, 1], [0.6, 1]) }],
  }));
  const quadro = useAnimatedStyle(() => ({
    opacity: interpolate(entrada.get(), [0, 0.5], [0, 1], Extrapolation.CLAMP) * interpolate(saida.get(), [0, 0.7], [1, 0], Extrapolation.CLAMP),
    transform: [
      { scale: interpolate(entrada.get(), [0, 1], [0.4, 1]) * interpolate(saida.get(), [0, 1], [1, 1.35]) },
      { rotate: `${interpolate(entrada.get(), [0, 1], [-14, 0])}deg` },
    ],
  }));
  const anelA = useAnimatedStyle(() => ({
    opacity: interpolate(anel1.get(), [0, 0.1, 1], [0, 0.6, 0], Extrapolation.CLAMP) * interpolate(saida.get(), [0, 0.3], [1, 0], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(anel1.get(), [0, 1], [1, 2.3]) }],
  }));
  const anelB = useAnimatedStyle(() => ({
    opacity: interpolate(anel2.get(), [0, 0.1, 1], [0, 0.45, 0], Extrapolation.CLAMP) * interpolate(saida.get(), [0, 0.3], [1, 0], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(anel2.get(), [0, 1], [1, 2.3]) }],
  }));
  const nomeEstilo = useAnimatedStyle(() => ({
    opacity: nome.get() * interpolate(saida.get(), [0, 0.5], [1, 0], Extrapolation.CLAMP),
    transform: [{ translateY: interpolate(nome.get(), [0, 1], [18, 0]) }],
  }));
  const barraEstilo = useAnimatedStyle(() => ({ transform: [{ translateX: interpolate(carga.get(), [0, 1], [-BARRA * 0.5, BARRA]) }] }));

  return (
    <Animated.View
      pointerEvents={pronto && tempoMinimo ? 'none' : 'auto'}
      style={[StyleSheet.absoluteFill, { backgroundColor: estado.tinta, zIndex: 1000, overflow: 'hidden' }, fundo]}
      onLayout={(e) => {
        const { width: w, height: h } = e.nativeEvent.layout;
        if (w > 0 && h > 0 && (w !== medida?.width || h !== medida?.height)) setMedida({ width: w, height: h });
        void SplashScreen.hideAsync();
      }}
      accessibilityLabel="Abrindo o Rede Confiança">
      {/* fundo: degradê da marca, escuro nas bordas */}
      <LinearGradient
        colors={[estado.tinta, '#1A0F0A', estado.tinta]}
        locations={[0, 0.5, 1]}
        style={StyleSheet.absoluteFill}
      />
      {/* brilho laranja atrás do quadro */}
      <Animated.View style={[naPosicao(BRILHO), { borderRadius: BRILHO / 2, overflow: 'hidden' }, brilho]}>
        <LinearGradient colors={[`${marca[500]}55`, `${marca[700]}22`, 'transparent']} locations={[0, 0.45, 1]} start={{ x: 0.5, y: 0.5 }} end={{ x: 1, y: 1 }} style={{ flex: 1 }} />
      </Animated.View>

      {/* anéis pulsando */}
      <Animated.View style={[naPosicao(QUADRO), { borderRadius: 36, borderWidth: 2, borderColor: marca[500] }, anelA]} />
      <Animated.View style={[naPosicao(QUADRO), { borderRadius: 36, borderWidth: 1.5, borderColor: marca[400] }, anelB]} />

      {/* o quadro com o símbolo */}
      <Animated.View
        style={[
          naPosicao(QUADRO),
          { borderRadius: 34, overflow: 'hidden', boxShadow: `0px 18px 48px ${marca[500]}55, 0px 6px 16px rgba(0,0,0,0.6)` },
          quadro,
        ]}>
        <LinearGradient colors={[marca[400], marca[600], marca[800]]} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
          <Image source={require('@/assets/images/logo-simbolo.png')} style={{ width: SIMBOLO, height: SIMBOLO * PROPORCAO }} contentFit="contain" />
        </LinearGradient>
      </Animated.View>

      {/* nome e carregando */}
      <Animated.View style={[{ position: 'absolute', left: 0, width, top: cy + QUADRO / 2 + 32, alignItems: 'center', gap: 8 }, nomeEstilo]}>
        <Texto variante="titulo1" tom="branco" style={{ letterSpacing: 0.3 }}>
          Rede Confiança
        </Texto>
        <Texto variante="rotulo" tom="branco" style={{ opacity: 0.55, letterSpacing: 2.4 }}>
          PORTAL DO COLABORADOR
        </Texto>
        <View style={{ marginTop: 14, width: BARRA, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.1)', overflow: 'hidden' }}>
          <Animated.View style={[{ width: BARRA / 2, height: 3, borderRadius: 2, backgroundColor: marca[500] }, barraEstilo]} />
        </View>
      </Animated.View>
    </Animated.View>
  );
}
