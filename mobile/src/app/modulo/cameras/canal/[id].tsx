import { Image } from 'expo-image';
import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { type GestureResponderEvent, type LayoutChangeEvent, PanResponder, RefreshControl, ScrollView, View } from 'react-native';

import { confirmar, Interruptor, Secao } from '@/components/modulos/cameras/pecas';
import { EsqueletoBloco } from '@/components/modulos/comum';
import { BarraDetalhe, Botao, BotaoIcone, Campo, Cartao, Chip, EstadoErro, Icone, Pressionavel, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useCanalCameras, useFocado, useSalvarCanal } from '@/hooks/modulos/cameras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CanalDetalhe, Sentido, TipoZona, Zona } from '@/services/modulos/cameras';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

const COR_ZONA: Record<TipoZona, string> = { MOSTRUARIO: '#E74C3C', PORTA: '#3B82F6', MESA: '#F39C12', TELA: '#8E44AD' };
const ROTULO_SENTIDO: Record<Sentido, string> = { direita: 'Para a direita', esquerda: 'Para a esquerda', cima: 'Para cima', baixo: 'Para baixo' };
const SETA: Record<Sentido, string> = { direita: '→', esquerda: '←', cima: '↑', baixo: '↓' };

type Ponto = { x: number; y: number };

/**
 * A câmera (a janela da câmera na tela da loja da web): nome, análise ligada e as áreas marcadas sobre a imagem.
 * Desenhar = arrastar o dedo na imagem (como o mouse na web); na porta, o sentido do arraste é o sentido de quem entra.
 * Salvar passa pela regra da web (cameras/views.py canal_salvar: até 12 áreas, nomes sem repetir) e a loja usa no próximo sinal.
 */
export default function CanalCamera() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const numero = Number(id);
  const focado = useFocado();
  const consulta = useCanalCameras(numero, focado);
  const { data } = consulta;

  return (
    <Tela>
      <BarraDetalhe
        titulo={data?.titulo ?? 'Câmera'}
        direita={data ? <BotaoIcone icone="open-outline" rotulo="Abrir a loja no portal" onPress={() => abrirNoPortal(data.caminho_web, data.loja.nome)} /> : undefined}
      />
      {consulta.isPending ? (
        <View className="gap-4 p-5">
          <EsqueletoBloco linhas={4} />
          <EsqueletoBloco linhas={3} />
        </View>
      ) : consulta.isError || !data ? (
        <EstadoErro mensagem={mensagemDoErro(consulta.error)} aoTentar={() => void consulta.refetch()} />
      ) : (
        <Editor key={data.id} canal={data} atualizando={consulta.isRefetching} aoAtualizar={() => void consulta.refetch()} />
      )}
    </Tela>
  );
}

function nomeNovo(tipo: TipoZona, zonas: Zona[], rotulos: Record<string, string>) {
  // Como a web (templates/cameras/loja.html nomeNovo): o rótulo do tipo, numerado a partir da segunda.
  const n = zonas.filter((z) => z.tipo === tipo).length + 1;
  const base = rotulos[tipo] ?? tipo;
  return n > 1 ? `${base} ${n}` : base;
}

function Editor({ canal, atualizando, aoAtualizar }: { canal: CanalDetalhe; atualizando: boolean; aoAtualizar: () => void }) {
  const cores = useCores();
  const salvar = useSalvarCanal(canal.id);
  const [nome, setNome] = useState(canal.nome);
  const [ia, setIa] = useState(canal.ia_ativa);
  const [zonas, setZonas] = useState<Zona[]>(canal.zonas);
  const [tipo, setTipo] = useState<TipoZona>('MOSTRUARIO');
  const [desenhando, setDesenhando] = useState(false);
  const [escolhida, setEscolhida] = useState<number | null>(null);
  // O arraste em andamento: onde o dedo encostou (a) e onde está agora (b).
  const [arraste, setArraste] = useState<{ a: Ponto; b: Ponto } | null>(null);
  const [tamanho, setTamanho] = useState({ largura: 0, altura: 0 });
  const rotulos = Object.fromEntries(canal.tipos_zona.map((t) => [t.valor, t.rotulo]));
  const mudou = nome !== canal.nome || ia !== canal.ia_ativa || JSON.stringify(zonas) !== JSON.stringify(canal.zonas);
  const cheio = zonas.length >= canal.maximo_zonas;

  // O arraste lido pela posição dentro da imagem (0 a 1), com as áreas sem receber toque enquanto desenha.
  const ponto = (e: GestureResponderEvent): Ponto => ({
    x: Math.max(0, Math.min(1, e.nativeEvent.locationX / (tamanho.largura || 1))),
    y: Math.max(0, Math.min(1, e.nativeEvent.locationY / (tamanho.altura || 1))),
  });
  const caixa = (a: Ponto, b: Ponto) => ({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(b.x - a.x), h: Math.abs(b.y - a.y) });
  const arrastar = PanResponder.create({
    onStartShouldSetPanResponder: () => desenhando && !cheio,
    onMoveShouldSetPanResponder: () => desenhando && !cheio,
    onPanResponderTerminationRequest: () => false,
    onPanResponderGrant: (e) => {
      const p = ponto(e);
      setArraste({ a: p, b: p });
    },
    onPanResponderMove: (e) => {
      const b = ponto(e);
      setArraste((atual) => (atual ? { ...atual, b } : atual));
    },
    onPanResponderRelease: (e) => {
      const a = arraste?.a;
      setArraste(null);
      if (!a) return;
      const b = ponto(e);
      const c = caixa(a, b);
      if (c.w <= 0.02 || c.h <= 0.02) return;
      const nova: Zona = { ...c, tipo, nome: nomeNovo(tipo, zonas, rotulos) };
      if (tipo === 'PORTA') {
        // Igual à web: a imagem é 16:9, compara o que a pessoa viu arrastar.
        const dx = ((b.x - a.x) * 16) / 9;
        const dy = b.y - a.y;
        nova.sentido = Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'direita' : 'esquerda') : dy > 0 ? 'baixo' : 'cima';
      }
      setZonas((z) => [...z, nova]);
      setEscolhida(zonas.length);
    },
    onPanResponderTerminate: () => setArraste(null),
  });
  const rascunho = arraste ? caixa(arraste.a, arraste.b) : null;

  function mudarZona(i: number, parte: Partial<Zona>) {
    setZonas((z) => z.map((zona, j) => (j === i ? { ...zona, ...parte } : zona)));
  }

  async function gravar() {
    const ok = await confirmar(
      'Salvar a câmera?',
      `${zonas.length} área(s), análise ${ia ? 'ligada' : 'desligada'}. A loja passa a usar no próximo sinal do agente.`,
      'Salvar',
    );
    if (!ok) return;
    salvar.mutate({ nome, ia_ativa: ia, zonas }, { onSuccess: (r) => setZonas(r.zonas) });
  }

  const zona = escolhida != null ? zonas[escolhida] : null;

  return (
    <ScrollView
      scrollEnabled={!desenhando}
      contentContainerStyle={{ padding: 20, paddingTop: 8, gap: 16, paddingBottom: 48 }}
      keyboardShouldPersistTaps="handled"
      refreshControl={<RefreshControl refreshing={atualizando} onRefresh={aoAtualizar} tintColor={marca[500]} colors={[marca[500]]} />}>
      <Cartao style={{ padding: 12, gap: 10 }}>
        <View
          onLayout={(e: LayoutChangeEvent) => setTamanho({ largura: e.nativeEvent.layout.width, altura: e.nativeEvent.layout.height })}
          style={{ aspectRatio: 16 / 9, borderRadius: 10, overflow: 'hidden', backgroundColor: cores.superficie3, borderWidth: desenhando ? 2 : 0, borderColor: marca[500] }}
          {...arrastar.panHandlers}>
          {canal.foto ? (
            <Image source={{ uri: canal.foto }} style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }} contentFit="fill" cachePolicy="memory" accessibilityLabel={`Imagem de ${canal.titulo}`} />
          ) : (
            <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, alignItems: 'center', justifyContent: 'center', gap: 6 }} pointerEvents="none">
              <Icone nome="videocam-off-outline" tamanho={22} cor={cores.texto3} />
              <Texto variante="legenda" tom="fraco">
                Pedindo a imagem à loja…
              </Texto>
            </View>
          )}
          <View style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }} pointerEvents={desenhando ? 'none' : 'box-none'}>
            {zonas.map((z, i) => (
              <Pressionavel
                key={`${z.nome}-${i}`}
                onPress={() => setEscolhida(i === escolhida ? null : i)}
                accessibilityLabel={`Área ${z.nome}`}
                escala={1}
                style={{
                  position: 'absolute',
                  left: `${z.x * 100}%`,
                  top: `${z.y * 100}%`,
                  width: `${z.w * 100}%`,
                  height: `${z.h * 100}%`,
                  borderWidth: i === escolhida ? 3 : 2,
                  borderColor: COR_ZONA[z.tipo],
                  backgroundColor: comAlfa(COR_ZONA[z.tipo], i === escolhida ? 0.3 : 0.15),
                }}>
                <Texto variante="legenda" numberOfLines={1} style={{ color: '#FFFFFF', fontSize: 11, backgroundColor: COR_ZONA[z.tipo], alignSelf: 'flex-start', paddingHorizontal: 4 }}>
                  {z.tipo === 'PORTA' && z.sentido ? `${z.nome} ${SETA[z.sentido]}` : z.nome}
                </Texto>
              </Pressionavel>
            ))}
            {rascunho ? (
              <View
                pointerEvents="none"
                style={{
                  position: 'absolute',
                  left: `${rascunho.x * 100}%`,
                  top: `${rascunho.y * 100}%`,
                  width: `${rascunho.w * 100}%`,
                  height: `${rascunho.h * 100}%`,
                  borderWidth: 2,
                  borderStyle: 'dashed',
                  borderColor: COR_ZONA[tipo],
                  backgroundColor: comAlfa(COR_ZONA[tipo], 0.15),
                }}
              />
            ) : null}
          </View>
        </View>
        <Texto variante="legenda" tom="fraco">
          {desenhando
            ? cheio
              ? `Já são ${canal.maximo_zonas} áreas, o máximo. Apague uma para marcar outra.`
              : `Arraste o dedo na imagem para marcar ${rotulos[tipo] ?? 'a área'}${tipo === 'PORTA' ? ' no sentido de quem ENTRA na loja' : ''}.`
            : 'Toque numa área para ajustar ou apagar. A imagem atualiza sozinha enquanto a tela está aberta.'}
        </Texto>
        <View className="flex-row flex-wrap gap-2">
          {canal.tipos_zona.map((t) => (
            <Chip key={t.valor} rotulo={t.rotulo} ativo={desenhando && tipo === t.valor} onPress={() => {
              setTipo(t.valor);
              setDesenhando(true);
              setEscolhida(null);
            }} />
          ))}
        </View>
        <Botao
          titulo={desenhando ? 'Parar de marcar' : 'Marcar área'}
          icone={desenhando ? 'hand-left-outline' : 'scan-outline'}
          variante="secundario"
          tamanho="sm"
          onPress={() => setDesenhando((v) => !v)}
        />
      </Cartao>

      {zona && escolhida != null ? (
        <Secao icone="crop-outline" titulo="Área escolhida" cor={COR_ZONA[zona.tipo]}>
          <Campo rotulo="Nome da área" value={zona.nome} onChangeText={(v) => mudarZona(escolhida, { nome: v.slice(0, 36) })} />
          <View className="flex-row flex-wrap gap-2">
            {canal.tipos_zona.map((t) => (
              <Chip
                key={t.valor}
                rotulo={t.rotulo}
                ativo={zona.tipo === t.valor}
                onPress={() => mudarZona(escolhida, { tipo: t.valor, sentido: t.valor === 'PORTA' ? (zona.sentido ?? 'baixo') : undefined })}
              />
            ))}
          </View>
          {zona.tipo === 'PORTA' ? (
            <View className="gap-2">
              <Texto variante="legenda" style={{ color: cores.texto2 }}>
                Sentido de quem entra na loja
              </Texto>
              <View className="flex-row flex-wrap gap-2">
                {canal.sentidos.map((s) => (
                  <Chip key={s} rotulo={`${SETA[s]} ${ROTULO_SENTIDO[s]}`} ativo={zona.sentido === s} onPress={() => mudarZona(escolhida, { sentido: s })} />
                ))}
              </View>
            </View>
          ) : null}
          <Botao
            titulo="Apagar esta área"
            icone="trash-outline"
            variante="perigo"
            tamanho="sm"
            onPress={() => {
              setZonas((z) => z.filter((_, j) => j !== escolhida));
              setEscolhida(null);
            }}
          />
        </Secao>
      ) : null}

      <Secao icone="videocam-outline" titulo="Câmera">
        <Campo rotulo="Nome" placeholder={`Câmera ${canal.numero}`} value={nome} onChangeText={(v) => setNome(v.slice(0, 80))} />
        <Interruptor rotulo="Analisar esta câmera" ajuda="Desligada, a loja não gera alerta nem medição por ela." valor={ia} aoMudar={setIa} />
        <Texto variante="legenda" tom="fraco">
          {zonas.length ? `${zonas.length} área(s) marcada(s).` : 'Sem área marcada: a câmera não mede porta, mesa nem matinal.'}
        </Texto>
        <Botao titulo="Salvar câmera" icone="save-outline" carregando={salvar.isPending} desativado={!mudou} onPress={() => void gravar()} />
        {salvar.isError ? (
          <Texto variante="legenda" tom="perigo">
            {mensagemDoErro(salvar.error)}
          </Texto>
        ) : salvar.data?.mensagem && !mudou ? (
          <Texto variante="legenda" style={{ color: estado.sucesso }}>
            {salvar.data.mensagem}
          </Texto>
        ) : null}
      </Secao>
    </ScrollView>
  );
}
