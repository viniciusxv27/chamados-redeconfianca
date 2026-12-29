import { type Href, router } from 'expo-router';
import { useState } from 'react';
import { Alert } from 'react-native';

import { Alternar, Aviso, Secao } from '@/components/modulos/cartoes/pecas';
import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { Anexos } from '@/components/modulos/orcamentos_compras/anexos';
import { CamposCotacao, COTACAO_VAZIA, faltaNaCotacao, INDIGO_COMPRAS, ResultadoAnalise } from '@/components/modulos/orcamentos_compras/pecas';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useFormularioCompras, useGravarCompras } from '@/hooks/modulos/orcamentos_compras';
import { type ArquivoLocal, type Cotacao, orcamentosCompras } from '@/services/modulos/orcamentos_compras';

type Linha = { c: Cotacao; anexos: ArquivoLocal[] };
const vazia = (): Linha => ({ c: { ...COTACAO_VAZIA }, anexos: [] });

/** Novo orçamento (/orcamentos-compras/novo/): até 6 cotações, cada uma com até 10 anexos, e o "Estimar preço" da IA. */
export default function NovoOrcamento() {
  const { data, isPending, error, refetch } = useFormularioCompras();
  const [titulo, setTitulo] = useState('');
  const [descricao, setDescricao] = useState('');
  const [anexos, setAnexos] = useState<ArquivoLocal[]>([]);
  const [prioridade, setPrioridade] = useState('MEDIA');
  const [linhas, setLinhas] = useState<Linha[]>(() => [vazia(), vazia(), vazia()]);
  const [enviar, setEnviar] = useState(true);
  const [erro, setErro] = useState('');
  const criar = useGravarCompras(orcamentosCompras.criar);
  const estimar = useGravarCompras(() => orcamentosCompras.analisar(titulo.trim(), descricao.trim(), []));

  const mudar = (i: number, l: Partial<Linha>) => setLinhas((todas) => todas.map((x, n) => (n === i ? { ...x, ...l } : x)));

  function lancar() {
    const falta = linhas.map((l, i) => faltaNaCotacao(l.c, i + 1, l.anexos.length > 0)).find(Boolean);
    const cheias = linhas.filter((l) => l.c.fornecedor.trim());
    if (!titulo.trim()) return setErro('Diga qual é o serviço ou produto.');
    if (falta) return setErro(falta);
    if (!cheias.length) return setErro('Coloque pelo menos um orçamento (fornecedor e preço).');
    setErro('');
    criar.mutate(
      { titulo: titulo.trim(), descricao: descricao.trim(), prioridade, anexos, enviar, opcoes: cheias.map((l) => ({ ...l.c, anexos: l.anexos })) },
      {
        onSuccess: (r) => {
          Alert.alert('Orçamento lançado', r.mensagem);
          router.replace(`/modulo/orcamentos_compras/${r.id}` as Href);
        },
        onError: (e) => setErro(mensagemDoErro(e)),
      },
    );
  }

  return (
    <TelaModulo titulo="Novo orçamento" subtitulo="Orçamentos de Compras" carregando={isPending} erro={error} aoAtualizar={() => void refetch()} esqueleto="detalhe">
      {data ? (
        <>
          <Cartao style={{ padding: 16, gap: 14 }}>
            <Campo rotulo="Serviço ou produto" value={titulo} onChangeText={setTitulo} maxLength={200} placeholder="Ex.: Ar-condicionado 12.000 BTUs" />
            <Campo rotulo="Detalhes" value={descricao} onChangeText={setDescricao} maxLength={5000} multiline placeholder="Quantidade, loja, por que precisa…" />
            <Anexos rotulo="Anexos dos detalhes (opcional)" arquivos={anexos} aoMudar={setAnexos} maximo={data.max_anexos} extensoes={data.extensoes} maxMb={data.max_mb} cor={INDIGO_COMPRAS} />
            <EscolhaEmChips rotulo="Prioridade" opcoes={data.prioridades} valor={prioridade} aoEscolher={setPrioridade} />
            <Botao titulo={estimar.isPending ? 'Estimando…' : 'Estimar preço com a IA'} icone="sparkles-outline" variante="secundario" carregando={estimar.isPending} desativado={!titulo.trim() || !data.ia_configurada} onPress={() => estimar.mutate(undefined)} />
            <Texto variante="legenda" tom="fraco">
              {data.ia_configurada ? 'A estimativa leva até 1 minuto e não salva o orçamento.' : 'IA indisponível: a chave da OpenAI não está configurada no portal.'}
            </Texto>
            {estimar.isError ? <Aviso texto={mensagemDoErro(estimar.error)} cor={estado.perigo} /> : null}
          </Cartao>
          {estimar.data ? <ResultadoAnalise a={estimar.data.analise} /> : null}

          {linhas.map((l, i) => (
            <Secao key={i} titulo={`Orçamento ${i + 1}`}>
              <Cartao style={{ padding: 16, gap: 14 }}>
                <CamposCotacao c={l.c} aoMudar={(c) => mudar(i, { c })} />
                <Anexos rotulo="Anexos (opcional)" arquivos={l.anexos} aoMudar={(anexos) => mudar(i, { anexos })} maximo={data.max_anexos} extensoes={data.extensoes} maxMb={data.max_mb} cor={INDIGO_COMPRAS} />
              </Cartao>
            </Secao>
          ))}
          {linhas.length < data.max_opcoes ? <Botao titulo="Mais um orçamento" icone="add" variante="fantasma" onPress={() => setLinhas((t) => [...t, vazia()])} /> : null}

          <Cartao style={{ padding: 16 }}>
            <Alternar
              rotulo="Mandar agora para o grupo de compras"
              valor={enviar}
              aoMudar={setEnviar}
              ajuda={data.tem_grupo ? 'Vai pelo WhatsApp em PDF, com os preços e os botões para responder.' : 'Nenhum grupo escolhido ainda: o orçamento fica só no portal.'}
            />
          </Cartao>
          {erro ? (
            <Texto variante="legenda" tom="perigo">
              {erro}
            </Texto>
          ) : null}
          <Botao titulo="Lançar orçamento" icone="paper-plane-outline" carregando={criar.isPending} onPress={lancar} />
        </>
      ) : null}
    </TelaModulo>
  );
}
