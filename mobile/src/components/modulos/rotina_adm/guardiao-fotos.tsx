/**
 * Missão Guardião · Organização de Loja (missão 10, Ciclo 1 — dez/2026): as fotos da loja e do estoque, como o
 * templates/rotina_adm/guardiao/_organizacao.html da web. A loja envia no próprio mês (câmera ou galeria); quem gere
 * (Operações) aprova ou reprova com uma observação, que vai para o ADM no sino (na reprovação ela é obrigatória).
 * Mês homologado não muda mais.
 */
import { Image } from 'expo-image';
import * as ImagePicker from 'expo-image-picker';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { abrirArquivo } from '@/components/modulos/comum';
import { Botao, Campo, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, raios } from '@/constants/theme';
import { useFotoGuardiao } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import type { FotoLocal, Guardiao, Missao } from '@/services/modulos/rotina_adm';

import { avisarErro, avisarOk, dataHoraCurta, Folha } from './pecas';

type Ambiente = NonNullable<Missao['ambientes']>[number];
type Foto = Ambiente['fotos'][number];

const COR_FOTO: Record<Foto['status'], string> = { PENDENTE: estado.info, APROVADA: estado.sucesso, REPROVADA: estado.perigo };

async function escolherFotos(camera: boolean, quantas: number): Promise<FotoLocal[]> {
  const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
  if (!permissao.granted) {
    Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para enviar.');
    return [];
  }
  const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7, allowsMultipleSelection: !camera && quantas > 1, selectionLimit: Math.max(quantas, 1) };
  const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
  if (r.canceled) return [];
  // O portal aceita JPG, PNG ou WEBP e refaz em JPEG; o seletor já entrega JPEG na maioria dos aparelhos.
  return r.assets.slice(0, Math.max(quantas, 1)).map((a, i) => ({ uri: a.uri, nome: a.fileName ?? `foto-${Date.now()}-${i}.jpg`, tipo: a.mimeType ?? 'image/jpeg' }));
}

export function FotosOrganizacao({ m, g }: { m: Missao; g: Guardiao }) {
  const enviar = useFotoGuardiao();
  const [avaliando, setAvaliando] = useState<{ foto: Foto; acao: 'aprovar' | 'reprovar' } | null>(null);
  const [motivo, setMotivo] = useState('');
  const homologado = !!g.homologado;
  const podeEnviar = g.pode_marcar && g.mes_atual && !homologado;

  function base() {
    return { pessoa: g.gestor ? g.pessoa.id : undefined, mes: g.mes, loja: g.lojas?.length ? g.loja?.id : undefined };
  }

  function rodar(campos: Parameters<typeof enviar.mutate>[0], depois?: () => void) {
    enviar.mutate(campos, {
      onSuccess: (r) => {
        depois?.();
        avisarOk(r.mensagem);
      },
      onError: (e) => avisarErro(e),
    });
  }

  async function mandar(a: Ambiente, camera: boolean) {
    const ja = a.fotos.filter((f) => f.status !== 'REPROVADA').length;
    const cabem = (g.fotos_por_ambiente ?? 10) - ja;
    if (cabem <= 0) {
      Alert.alert('Limite de fotos', `São até ${g.fotos_por_ambiente ?? 10} fotos por ambiente no mês.`);
      return;
    }
    const fotos = await escolherFotos(camera, cabem);
    if (fotos.length) rodar({ ...base(), acao: 'enviar', ambiente: a.chave, fotos });
  }

  function excluir(f: Foto) {
    Alert.alert('Excluir esta foto?', 'Ela sai do portal e do armazenamento.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Excluir', style: 'destructive', onPress: () => rodar({ ...base(), acao: 'excluir', foto: f.id }) },
    ]);
  }

  return (
    <View className="gap-3">
      {(m.ambientes ?? []).map((a) => (
        <View key={a.chave} className="gap-2">
          <View className="flex-row items-center gap-2">
            <Texto variante="corpoForte" className="flex-1">
              {a.nome}
            </Texto>
            <Selo
              texto={a.aprovado ? 'Aprovado' : a.ok ? 'Aguardando aprovação' : a.reprovado ? 'Reprovado' : 'Sem foto'}
              cor={a.aprovado ? estado.sucesso : a.ok ? estado.info : a.reprovado ? estado.perigo : '#6B7280'}
            />
          </View>
          {a.fotos.map((f, i) => (
            <CartaoFoto
              key={f.id}
              f={f}
              rotulo={`Foto ${i + 1} de ${a.nome.toLowerCase()}`}
              gestor={g.gestor && !homologado}
              podeExcluir={podeEnviar && f.status === 'PENDENTE'}
              ocupado={enviar.isPending}
              aoAvaliar={(acao) => {
                setMotivo(f.motivo ?? '');
                setAvaliando({ foto: f, acao });
              }}
              aoExcluir={() => excluir(f)}
            />
          ))}
          {podeEnviar ? (
            <View className="flex-row gap-2">
              <Botao
                titulo={a.chave === 'LOJA' ? 'Fotografar a loja' : 'Fotografar o estoque'}
                icone="camera-outline"
                tamanho="sm"
                variante={a.ok ? 'secundario' : 'primario'}
                carregando={enviar.isPending}
                onPress={() => void mandar(a, true)}
              />
              <Botao titulo="Da galeria" icone="images-outline" tamanho="sm" variante="secundario" desativado={enviar.isPending} onPress={() => void mandar(a, false)} />
            </View>
          ) : null}
        </View>
      ))}
      <Texto variante="legenda" tom="fraco">
        Os 10 pontos valem com ao menos uma foto da loja e uma do estoque enviadas no mês. Se todas de um ambiente forem reprovadas, envie outras até o fim do mês.
      </Texto>

      <Folha aberta={avaliando !== null} titulo={avaliando?.acao === 'aprovar' ? 'Aprovar a foto' : 'Reprovar a foto'} aoFechar={() => setAvaliando(null)}>
        <Campo value={motivo} onChangeText={setMotivo} rotulo={avaliando?.acao === 'aprovar' ? 'Observação para o ADM (opcional)' : 'Observação: o que a loja precisa corrigir?'} maxLength={500} multiline />
        <Botao
          titulo={avaliando?.acao === 'aprovar' ? 'Aprovar' : 'Reprovar'}
          icone={avaliando?.acao === 'aprovar' ? 'checkmark-circle-outline' : 'close-circle-outline'}
          desativado={avaliando?.acao === 'reprovar' && !motivo.trim()}
          carregando={enviar.isPending}
          onPress={() => avaliando && rodar({ ...base(), acao: avaliando.acao, foto: avaliando.foto.id, motivo: motivo.trim() }, () => setAvaliando(null))}
        />
      </Folha>
    </View>
  );
}

function CartaoFoto({
  f,
  rotulo,
  gestor,
  podeExcluir,
  ocupado,
  aoAvaliar,
  aoExcluir,
}: {
  f: Foto;
  rotulo: string;
  gestor: boolean;
  podeExcluir: boolean;
  ocupado: boolean;
  aoAvaliar: (acao: 'aprovar' | 'reprovar') => void;
  aoExcluir: () => void;
}) {
  const cores = useCores();
  return (
    <View className="flex-row gap-3" style={{ padding: 8, borderRadius: raios.md, borderWidth: 1, borderColor: cores.borda }}>
      <Pressionavel onPress={() => f.url && void abrirArquivo(f.url, 'foto.jpg')} accessibilityLabel={`${rotulo}: abrir`} accessibilityRole="imagebutton">
        <Image source={f.url ? { uri: f.url } : undefined} style={{ width: 72, height: 72, borderRadius: 8, backgroundColor: cores.superficie2 }} contentFit="cover" accessibilityLabel={rotulo} />
      </Pressionavel>
      <View className="flex-1 gap-1">
        <View className="flex-row items-center gap-2">
          <Texto variante="legenda" tom="suave" className="flex-1" numberOfLines={1}>
            {dataHoraCurta(f.enviada_em)}
            {f.enviada_por ? ` · ${f.enviada_por}` : ''}
          </Texto>
          <Selo texto={f.status_nome} cor={COR_FOTO[f.status]} />
        </View>
        {f.motivo ? (
          <Texto variante="legenda" style={{ color: f.status === 'REPROVADA' ? estado.perigo : cores.texto2 }}>
            {f.motivo}
          </Texto>
        ) : null}
        {gestor || podeExcluir ? (
          <View className="flex-row flex-wrap gap-2">
            {gestor && f.status !== 'APROVADA' ? <Botao titulo="Aprovar" icone="checkmark-outline" tamanho="sm" variante="secundario" desativado={ocupado} onPress={() => aoAvaliar('aprovar')} /> : null}
            {gestor && f.status !== 'REPROVADA' ? <Botao titulo="Reprovar" icone="close-outline" tamanho="sm" variante="secundario" desativado={ocupado} onPress={() => aoAvaliar('reprovar')} /> : null}
            {podeExcluir ? <Botao titulo="Excluir" icone="trash-outline" tamanho="sm" variante="fantasma" desativado={ocupado} onPress={aoExcluir} /> : null}
          </View>
        ) : null}
      </View>
    </View>
  );
}
