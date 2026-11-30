import { Image } from 'expo-image';
import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { CampoData, confirmar, dataDoIso, escolherFoto, Interruptor, isoDaData, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { cs, FotoPremio, Informacoes, VERDE_MERCADINHO } from '@/components/modulos/mercadinho/pecas';
import { BarraDetalhe, Botao, BotaoIcone, CabecalhoGrande, Campo, Cartao, EsqueletoDetalhe, EstadoErro, Icone, Selo, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, raios } from '@/constants/theme';
import { useAcaoPremio, useFormularioPremio, usePremioGestao, useSalvarPremio } from '@/hooks/modulos/mercadinho';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { CampoResgate, DadosPremio, PremioFormulario, Prioridade } from '@/services/modulos/mercadinho';
import { tempoRelativo } from '@/utils/formatar';

const VAZIO: DadosPremio = {
  nome: '',
  descricao: '',
  categoria: null,
  valor: '',
  desconto: '',
  prioridade: 'NORMAL',
  estoque: '',
  ilimitado: false,
  termos: '',
  valido_ate: '',
  ativo: true,
  remover_imagem: false,
  campos: [],
  imagem: null,
};

function doServidor(p: PremioFormulario): DadosPremio {
  return {
    nome: p.nome,
    descricao: p.descricao,
    categoria: p.categoria?.id ?? null,
    valor: String(p.valor ?? ''),
    desconto: p.desconto_percentual != null ? String(p.desconto_percentual) : '',
    prioridade: p.prioridade,
    estoque: p.estoque_disponivel != null ? String(p.estoque_disponivel) : '',
    ilimitado: p.ilimitado,
    termos: p.termos,
    valido_ate: p.valido_ate ?? '',
    ativo: p.ativo,
    remover_imagem: false,
    campos: p.campos,
    imagem: null,
  };
}

/** Cadastrar (prizes/create.html) ou editar (prizes/edit.html) um prêmio, com foto e os campos do resgate. */
export default function FormularioPremio() {
  const { id } = useLocalSearchParams<{ id?: string }>();
  const premioId = Number(id) || 0;
  const existente = usePremioGestao(premioId);
  if (premioId && !existente.data) {
    return (
      <Tela>
        <BarraDetalhe titulo="Prêmio" />
        <View style={{ padding: 20 }}>{existente.error ? <EstadoErro mensagem={mensagemDoErro(existente.error)} aoTentar={() => void existente.refetch()} /> : <EsqueletoDetalhe />}</View>
      </Tela>
    );
  }
  return <Formulario premioId={premioId} p={existente.data} />;
}

function Formulario({ premioId, p }: { premioId: number; p: PremioFormulario | undefined }) {
  const opcoes = useFormularioPremio();
  const salvar = useSalvarPremio(premioId || null);
  const acao = useAcaoPremio();
  const cores = useCores();
  const [f, setF] = useState<DadosPremio>(() => (p ? doServidor(p) : VAZIO));
  const [validade, setValidade] = useState(() => dataDoIso(p?.valido_ate));

  const mudar = <K extends keyof DadosPremio>(k: K, v: DadosPremio[K]) => setF((a) => ({ ...a, [k]: v }));
  const mudarCampo = (i: number, c: Partial<CampoResgate>) => mudar('campos', f.campos.map((x, n) => (n === i ? { ...x, ...c } : x)));

  const categorias = p?.categorias ?? opcoes.data?.categorias ?? [];
  const prioridades = (p?.prioridades ?? opcoes.data?.prioridades ?? []) as { valor: Prioridade; rotulo: string }[];
  const valor = Number(f.valor.replace(',', '.'));
  const desconto = Number(f.desconto.replace(',', '.'));
  const final = f.desconto && valor > 0 && desconto > 0 && desconto < 100 ? valor - (valor * desconto) / 100 : null;

  async function trocarFoto(origem: 'galeria' | 'camera') {
    const foto = await escolherFoto(origem);
    if (foto) setF((a) => ({ ...a, imagem: foto, remover_imagem: false }));
  }

  function enviar() {
    if (!f.nome.trim()) return Alert.alert('Prêmio', 'Informe o nome do prêmio.');
    if (!(valor > 0)) return Alert.alert('Prêmio', 'O valor em C$ precisa ser maior que zero.');
    if (validade && !isoDaData(validade)) return Alert.alert('Prêmio', 'Confira a data de validade (DD/MM/AAAA).');
    salvar.mutate(
      { ...f, valido_ate: validade ? isoDaData(validade) : '' },
      {
        onSuccess: (r) => Alert.alert('Prêmio salvo', r.mensagem, [{ text: 'OK', onPress: () => (router.canGoBack() ? router.back() : router.replace('/modulo/mercadinho/gestao/premios' as Href)) }]),
        onError: (e) => Alert.alert('Não deu para salvar', mensagemDoErro(e)),
      },
    );
  }

  const fotoAtual = f.imagem?.uri ?? (f.remover_imagem ? null : p?.imagem ?? null);

  return (
    <Tela>
      <BarraDetalhe
        direita={
          p && !p.excluido ? (
            <BotaoIcone
              icone="trash-outline"
              rotulo="Excluir prêmio"
              onPress={() =>
                confirmar('Excluir prêmio', `"${p.nome}" sai da vitrine e da gestão. Os resgates continuam no histórico.`, 'Excluir', () =>
                  acao.mutate({ id: p.id, acao: 'excluir' }, { onSuccess: () => router.back(), onError: (e) => Alert.alert('Não deu para excluir', mensagemDoErro(e)) }),
                )
              }
            />
          ) : undefined
        }
      />
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <ScrollView contentContainerStyle={{ paddingBottom: 60 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          <CabecalhoGrande titulo={premioId ? 'Editar prêmio' : 'Novo prêmio'} subtitulo="Gestão do Mercadinho" />
          <View style={{ paddingHorizontal: 20, gap: 18 }}>
            <Cartao style={{ padding: 16, gap: 12 }}>
              <View style={{ alignSelf: 'center', width: 160, borderRadius: raios.lg, overflow: 'hidden' }}>
                {fotoAtual ? <Image source={{ uri: fotoAtual }} style={{ width: 160, height: 160 }} contentFit="cover" /> : <FotoPremio uri={null} altura={160} />}
              </View>
              <View className="flex-row flex-wrap justify-center gap-2">
                <Botao titulo="Galeria" icone="images-outline" tamanho="sm" variante="secundario" onPress={() => void trocarFoto('galeria')} />
                <Botao titulo="Câmera" icone="camera-outline" tamanho="sm" variante="secundario" onPress={() => void trocarFoto('camera')} />
                {fotoAtual && premioId ? (
                  <Botao titulo="Tirar foto" icone="close-outline" tamanho="sm" variante="fantasma" onPress={() => setF((a) => ({ ...a, imagem: null, remover_imagem: true }))} />
                ) : null}
              </View>
            </Cartao>

            <Campo rotulo="Nome *" value={f.nome} onChangeText={(v) => mudar('nome', v)} maxLength={200} />
            <Campo rotulo="Descrição" value={f.descricao} onChangeText={(v) => mudar('descricao', v)} multiline />
            <Seletor rotulo="Categoria" placeholder="Sem categoria" itens={categorias} valor={f.categoria} aoEscolher={(v) => mudar('categoria', v)} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Campo rotulo="Valor (C$) *" keyboardType="decimal-pad" value={f.valor} onChangeText={(v) => mudar('valor', v)} />
              </View>
              <View className="flex-1">
                <Campo rotulo="Desconto (%)" keyboardType="decimal-pad" placeholder="Sem desconto" value={f.desconto} onChangeText={(v) => mudar('desconto', v)} />
              </View>
            </View>
            {final != null ? (
              <Texto variante="legenda" tom="suave">
                {`Sai por ${cs(final)} no resgate.`}
              </Texto>
            ) : null}

            <View className="gap-2">
              <Texto variante="rotulo" tom="fraco">
                Prioridade na vitrine
              </Texto>
              <Pilulas opcoes={prioridades} valor={f.prioridade} aoMudar={(v) => mudar('prioridade', v)} />
            </View>

            <Cartao style={{ padding: 16, gap: 14 }}>
              <Interruptor rotulo="Estoque ilimitado" valor={f.ilimitado} aoMudar={(v) => mudar('ilimitado', v)} />
              {!f.ilimitado ? (
                <Campo
                  rotulo={premioId ? 'Disponível agora' : 'Estoque'}
                  ajuda={
                    premioId && p
                      ? `Quanto ainda dá para resgatar. ${p.resgates_ativos} resgate(s) pendente(s)/aprovado(s)/entregue(s) já ocupam o estoque e somam sozinhos.`
                      : 'Pendentes, aprovados e entregues ocupam uma unidade cada.'
                  }
                  keyboardType="number-pad"
                  value={f.estoque}
                  onChangeText={(v) => mudar('estoque', v.replace(/\D/g, ''))}
                />
              ) : null}
              {premioId ? <Interruptor rotulo="Ativo na vitrine" valor={f.ativo} aoMudar={(v) => mudar('ativo', v)} /> : null}
            </Cartao>

            <CampoData rotulo="Válido até (opcional)" valor={validade} aoMudar={setValidade} atalhos={[30, 90]} />
            <Campo rotulo="Termos e condições" value={f.termos} onChangeText={(v) => mudar('termos', v)} multiline />

            <Cartao style={{ padding: 16, gap: 12 }}>
              <View className="flex-row items-center gap-2">
                <Icone nome="list-outline" tamanho={18} cor={cores.texto2} />
                <Texto variante="corpoForte" className="flex-1">
                  Pedir no resgate
                </Texto>
              </View>
              <Texto variante="legenda" tom="suave">
                Ex.: Numeração, Cor, Tamanho. Quem resgata preenche antes de confirmar.
              </Texto>
              {f.campos.map((c, i) => (
                <View key={i} className="gap-2" style={{ borderTopWidth: i ? 1 : 0, borderTopColor: cores.borda, paddingTop: i ? 12 : 0 }}>
                  <View className="flex-row items-center gap-2">
                    <View className="flex-1">
                      <Campo placeholder="Nome do campo" value={c.nome} maxLength={60} onChangeText={(v) => mudarCampo(i, { nome: v })} />
                    </View>
                    <BotaoIcone icone="trash-outline" rotulo="Tirar campo" onPress={() => mudar('campos', f.campos.filter((_, n) => n !== i))} />
                  </View>
                  <Interruptor rotulo="Obrigatório" valor={c.obrigatorio} aoMudar={(v) => mudarCampo(i, { obrigatorio: v })} />
                </View>
              ))}
              {f.campos.length < 10 ? (
                <Botao titulo="Adicionar campo" icone="add" tamanho="sm" variante="secundario" onPress={() => mudar('campos', [...f.campos, { nome: '', obrigatorio: true }])} />
              ) : null}
            </Cartao>

            <Botao titulo={premioId ? 'Salvar alterações' : 'Cadastrar prêmio'} icone="checkmark" tamanho="lg" carregando={salvar.isPending} onPress={enviar} style={{ backgroundColor: VERDE_MERCADINHO }} />

            {p?.resgates_recentes.length ? (
              <View className="gap-3">
                <Texto variante="titulo3">Resgates recentes</Texto>
                {p.resgates_recentes.map((r) => (
                  <Cartao key={r.id} style={{ padding: 14, gap: 8 }}>
                    <View className="flex-row items-center gap-2">
                      <Texto variante="corpoForte" className="flex-1" numberOfLines={1}>
                        {r.pessoa.nome}
                      </Texto>
                      <Selo texto={r.status_nome} cor={r.status === 'CANCELADO' ? estado.perigo : r.status === 'ENTREGUE' ? estado.sucesso : estado.alerta} />
                    </View>
                    <Texto variante="legenda" tom="fraco">
                      {`${cs(r.valor)} · ${tempoRelativo(r.resgatado_em)}`}
                    </Texto>
                    {r.informacoes.length ? <Informacoes itens={r.informacoes} /> : null}
                  </Cartao>
                ))}
                <Botao
                  titulo="Ver todos os resgates"
                  variante="fantasma"
                  onPress={() => router.push({ pathname: '/modulo/mercadinho/gestao/resgates', params: { premio: String(p.id), nome: p.nome } } as unknown as Href)}
                />
              </View>
            ) : null}
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </Tela>
  );
}
