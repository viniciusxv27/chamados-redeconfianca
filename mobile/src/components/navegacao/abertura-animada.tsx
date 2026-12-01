/**
 * Abertura do app com a marca.
 *
 * Centralização à prova de erro: uma camada que cobre a tela (top/left/right/bottom = 0)
 * e uma COLUNA no meio dela (flex, alignItems/justifyContent center) com tudo em fluxo
 * normal — nada de posição calculada nem de filho absoluto solto. Os anéis ficam dentro
 * de uma caixa de tamanho fixo do mesmo tamanho do quadro, então também nascem no centro.
 * O fundo é sempre escuro (não segue o tema), para o símbolo branco nunca sumir.
 *
 *   1. o quadro laranja com o símbolo cresce com mola;
 *   2. um anel laranja pulsa saindo dele;
 *   3. o nome sobe por baixo com uma barrinha de carregamento;
 *   4. sessão conferida + tempo mínimo: tudo esmaece com um leve zoom e revela o app.
 * "Reduzir movimento" ligado: só esmaece.
 */
import { Image } from 'expo-image';
import { LinearGradient } from 'expo-linear-gradient';
import * as SplashScreen from 'expo-splash-screen';
import { useEffect, useState } from 'react';
import { View } from 'react-native';
import Animated, {
  Easing,
  Extrapolation,
  interpolate,
  useAnimatedStyle,
  useReducedMotion,
  useSharedValue,
  withDelay,
  withRepeat,
  withSpring,
  withTiming,
} from 'react-native-reanimated';

import { Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';

const QUADRO = 112;
const SIMBOLO = 60;
const PROPORCAO = 464 / 440; // altura / largura do logo-simbolo.png
const BARRA = 96;

const COBRE_TUDO = { position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 } as const;

export function AberturaAnimada({ pronto, aoSair, aoTerminar }: { pronto: boolean; aoSair: () => void; aoTerminar: () => void }) {
  const reduzido = useReducedMotion();
  const entrada = useSharedValue(0);
  const anel = useSharedValue(0);
  const nome = useSharedValue(0);
  const carga = useSharedValue(0);
  const saida = useSharedValue(0);
  const [tempoMinimo, setTempoMinimo] = useState(false);

  useEffect(() => {
    if (reduzido) {
      entrada.set(1);
      nome.set(withTiming(1, { duration: 200 }));
    } else {
      entrada.set(withSpring(1, { damping: 14, stiffness: 120 }));
      anel.set(withDelay(350, withRepeat(withTiming(1, { duration: 1300, easing: Easing.out(Easing.cubic) }), -1, false)));
      nome.set(withDelay(300, withTiming(1, { duration: 550, easing: Easing.out(Easing.cubic) })));
      carga.set(withDelay(500, withRepeat(withTiming(1, { duration: 1000, easing: Easing.inOut(Easing.quad) }), -1, false)));
    }
    const t = setTimeout(() => setTempoMinimo(true), reduzido ? 300 : 1400);
    return () => clearTimeout(t);
  }, [reduzido, entrada, anel, nome, carga]);

  useEffect(() => {
    if (!pronto || !tempoMinimo) return;
    aoSair();
    saida.set(withTiming(1, { duration: reduzido ? 200 : 500, easing: Easing.inOut(Easing.cubic) }));
    const t = setTimeout(aoTerminar, reduzido ? 220 : 520);
    return () => clearTimeout(t);
  }, [pronto, tempoMinimo, reduzido, saida, aoSair, aoTerminar]);

  const camada = useAnimatedStyle(() => ({ opacity: interpolate(saida.get(), [0, 1], [1, 0], Extrapolation.CLAMP) }));
  const coluna = useAnimatedStyle(() => ({ transform: [{ scale: interpolate(saida.get(), [0, 1], [1, 1.08]) }] }));
  const quadro = useAnimatedStyle(() => ({
    opacity: interpolate(entrada.get(), [0, 0.4], [0, 1], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(entrada.get(), [0, 1], [0.5, 1]) }],
  }));
  const anelEstilo = useAnimatedStyle(() => ({
    opacity: interpolate(anel.get(), [0, 0.15, 1], [0, 0.55, 0], Extrapolation.CLAMP),
    transform: [{ scale: interpolate(anel.get(), [0, 1], [1, 1.9]) }],
  }));
  const nomeEstilo = useAnimatedStyle(() => ({
    opacity: nome.get(),
    transform: [{ translateY: interpolate(nome.get(), [0, 1], [12, 0]) }],
  }));
  const barraEstilo = useAnimatedStyle(() => ({ transform: [{ translateX: interpolate(carga.get(), [0, 1], [-BARRA / 2, BARRA]) }] }));

  return (
    <Animated.View
      pointerEvents={pronto && tempoMinimo ? 'none' : 'auto'}
      style={[COBRE_TUDO, { zIndex: 1000, backgroundColor: estado.tinta }, camada]}
      onLayout={() => void SplashScreen.hideAsync()}
      accessibilityLabel="Abrindo o Rede Confiança">
      <LinearGradient colors={[estado.tinta, '#1C110B', estado.tinta]} style={COBRE_TUDO} />

      <Animated.View style={[{ flex: 1, alignItems: 'center', justifyContent: 'center', paddingBottom: 40 }, coluna]}>
        {/* caixa do tamanho do quadro: o anel mora aqui dentro, então nasce no centro */}
        <View style={{ width: QUADRO, height: QUADRO }}>
          <Animated.View
            style={[{ position: 'absolute', top: 0, left: 0, width: QUADRO, height: QUADRO, borderRadius: 32, borderWidth: 2, borderColor: marca[500] }, anelEstilo]}
          />
          <Animated.View style={[{ width: QUADRO, height: QUADRO, borderRadius: 32, overflow: 'hidden' }, quadro]}>
            <LinearGradient
              colors={[marca[400], marca[600], marca[800]]}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 1 }}
              style={{ flex: 1, alignItems: 'center', justifyContent: 'center' }}>
              <Image source={require('@/assets/images/logo-simbolo.png')} style={{ width: SIMBOLO, height: SIMBOLO * PROPORCAO }} contentFit="contain" />
            </LinearGradient>
          </Animated.View>
        </View>

        <Animated.View style={[{ alignItems: 'center', marginTop: 28, gap: 6 }, nomeEstilo]}>
          <Texto variante="titulo1" tom="branco" style={{ textAlign: 'center' }}>
            Rede Confiança
          </Texto>
          <Texto variante="rotulo" tom="branco" style={{ opacity: 0.55, letterSpacing: 2.4, textAlign: 'center' }}>
            PORTAL DO COLABORADOR
          </Texto>
          <View style={{ marginTop: 16, width: BARRA, height: 3, borderRadius: 2, backgroundColor: 'rgba(255,255,255,0.12)', overflow: 'hidden' }}>
            <Animated.View style={[{ width: BARRA / 2, height: 3, borderRadius: 2, backgroundColor: marca[500] }, barraEstilo]} />
          </View>
        </Animated.View>
      </Animated.View>
    </Animated.View>
  );
}
