import { type Href, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Aviso, CampoData, dataBR, isoDaData, Secao, SeletorOpcao } from '@/components/modulos/cartoes/pecas';
import { LinhaValor, mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { Anexos } from '@/components/modulos/orcamentos_compras/anexos';
import { CampoDinheiro, dinheiroNoCampo } from '@/components/modulos/orcamentos_compras/pecas';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { BuscaColaborador, ROSA_RESCISAO } from '@/components/modulos/rescisoes/pecas';
import { Botao, Campo, Cartao, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useFormularioRescisao, useGravarRescisao, usePreviaPrazos } from '@/hooks/modulos/rescisoes';
import type { ArquivoLocal } from '@/services/modulos/orcamentos_compras';
import { CAMPOS, type Campos, type Colaborador, type Formulario, rescisoes } from '@/services/modulos/rescisoes';

const DATAS = ['admissao', 'data_aviso', 'data_desligamento'] as const;
const DINHEIRO = ['salario', 'valor_liquido'] as const;

/** Lançar (/rescisoes/nova/, ?pedido= do Acess) ou corrigir (/rescisoes/<id>/editar/, ?id=) — só o DP. */
export default function FormRescisao() {
  const { id: bruto, pedido } = useLocalSearchParams<{ id?: string; pedido?: string }>();
  const id = Number(bruto) || 0;
  const { data, isPending, error, refetch } = useFormularioRescisao(id, pedido ?? '');
  return (
    <TelaModulo titulo={id ? 'Editar rescisão' : 'Nova rescisão'} subtitulo={data?.nome || 'Departamento Pessoal'} carregando={isPending} erro={data ? undefined : error} aoAtualizar={data ? undefined : () => void refetch()} esqueleto="detalhe">
      {data ? <Form f={data} id={id} /> : null}
    </TelaModulo>
  );
}

/** Do servidor para a tela: datas em DD/MM/AAAA e dinheiro com vírgula. */
function paraTela(f: Formulario): Campos {
  const c = Object.fromEntries(CAMPOS.map((k) => [k, f.inicial[k] ?? ''])) as Campos;
  DATAS.forEach((k) => (c[k] = dataBR(c[k])));
  DINHEIRO.forEach((k) => (c[k] = dinheiroNoCampo(c[k])));
  return { ...c, forma_pagamento: c.forma_pagamento || 'PIX' };
}

function Form({ f, id }: { f: Formulario; id: number }) {
  const [c, setC] = useState<Campos>(() => paraTela(f));
  const [nome, setNome] = useState(f.inicial.colaborador_nome ?? '');
  const [docs, setDocs] = useState<Record<string, ArquivoLocal>>({});
  const [erro, setErro] = useState('');
  const salvar = useGravarRescisao((campos: Campos) => rescisoes.salvar(id, campos, docs));
  const mudar = (campo: keyof Campos) => (v: string) => setC((x) => ({ ...x, [campo]: v }));

  const iso = (campo: (typeof DATAS)[number]) => isoDaData(c[campo]) ?? '';
  const previa = usePreviaPrazos({ data_desligamento: iso('data_desligamento'), motivo: c.motivo, tipo_aviso: c.tipo_aviso, admissao: iso('admissao'), data_aviso: iso('data_aviso') }).data;

  function escolher(p: Colaborador) {
    setNome(p.nome);
    setC((x) => ({
      ...x,
      colaborador: String(p.id),
      cpf: p.cpf ?? '',
      cargo: p.cargo ?? '',
      admissao: dataBR(p.admissao),
      salario: dinheiroNoCampo(p.salario),
      filial: p.filial ? String(p.filial) : x.filial,
      cnpj_filial: p.cnpj_filial ?? '',
      empresa: p.empresa ?? '',
      dados_pagamento: p.pix ? `PIX: ${p.pix}` : x.dados_pagamento,
    }));
  }

  function enviar() {
    const invalida = DATAS.find((k) => c[k] && !isoDaData(c[k]));
    const falta = !c.colaborador
      ? 'Escolha o colaborador.'
      : !c.filial
        ? 'Escolha a filial.'
        : !c.motivo
          ? 'Escolha o motivo do desligamento.'
          : !c.tipo_aviso
            ? 'Escolha o tipo de aviso.'
            : !c.data_desligamento
              ? 'Informe a data do desligamento.'
              : invalida
                ? 'Confira as datas: use DD/MM/AAAA.'
                : '';
    setErro(falta);
    if (falta) return;
    salvar.mutate(
      { ...c, admissao: iso('admissao'), data_aviso: iso('data_aviso'), data_desligamento: iso('data_desligamento') },
      {
        onSuccess: (r) => {
          Alert.alert('Pronto', r.mensagem);
          if (id) router.back();
          else router.replace(`/modulo/rescisoes/${r.id}` as Href);
        },
        onError: (e) => setErro(mensagemDoErro(e)),
      },
    );
  }

  return (
    <>
      {f.devolucao ? <Aviso cor={estado.perigo} texto={`Devolvida para correção: ${f.devolucao}`} /> : null}
      <Secao titulo="Quem está saindo">
        <Cartao style={{ padding: 16, gap: 14 }}>
          {c.colaborador ? (
            <View className="flex-row items-center gap-3">
              <Texto variante="corpoForte" className="flex-1">
                {nome}
              </Texto>
              <Botao titulo="Trocar" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => mudar('colaborador')('')} />
            </View>
          ) : (
            <BuscaColaborador aoEscolher={escolher} />
          )}
          <Seletor rotulo="Filial" placeholder="Escolha" itens={f.filiais} valor={Number(c.filial) || null} aoEscolher={(v) => mudar('filial')(String(v))} />
          <Campo rotulo="CPF" keyboardType="number-pad" maxLength={14} value={c.cpf} onChangeText={mudar('cpf')} />
          <Campo rotulo="Cargo" maxLength={100} value={c.cargo} onChangeText={mudar('cargo')} />
          <CampoData rotulo="Admissão" valor={c.admissao} aoMudar={mudar('admissao')} />
          <CampoDinheiro rotulo="Salário" valor={c.salario} aoMudar={mudar('salario')} />
          <Campo rotulo="Empresa" maxLength={150} value={c.empresa} onChangeText={mudar('empresa')} />
          <Campo rotulo="CNPJ da filial" keyboardType="numbers-and-punctuation" maxLength={20} value={c.cnpj_filial} onChangeText={mudar('cnpj_filial')} />
        </Cartao>
      </Secao>

      <Secao titulo="Desligamento">
        <Cartao style={{ padding: 16, gap: 14 }}>
          <SeletorOpcao rotulo="Motivo" placeholder="Escolha" opcoes={f.motivos} valor={c.motivo} aoEscolher={mudar('motivo')} />
          <SeletorOpcao rotulo="Tipo de aviso" placeholder="Escolha" opcoes={f.avisos} valor={c.tipo_aviso} aoEscolher={mudar('tipo_aviso')} />
          <CampoData rotulo="Data do aviso" valor={c.data_aviso} aoMudar={mudar('data_aviso')} />
          <CampoData rotulo="Data do desligamento" valor={c.data_desligamento} aoMudar={mudar('data_desligamento')} />
          {previa ? (
            <View className="gap-1">
              <LinhaValor rotulo="Enviar à aprovação até" valor={dataBR(previa.envio)} />
              <LinhaValor rotulo="Pagar até" valor={dataBR(previa.pagamento)} destaque cor={ROSA_RESCISAO} />
              <LinhaValor rotulo="eSocial até" valor={dataBR(previa.esocial)} />
              <LinhaValor rotulo="Aviso prévio" valor={previa.dias_aviso ? `${previa.dias_aviso} dias` : 'Não devido'} />
            </View>
          ) : null}
        </Cartao>
      </Secao>

      <Secao titulo="Pagamento">
        <Cartao style={{ padding: 16, gap: 14 }}>
          <CampoDinheiro rotulo="Valor líquido" valor={c.valor_liquido} aoMudar={mudar('valor_liquido')} />
          <EscolhaEmChips rotulo="Forma" opcoes={f.formas} valor={c.forma_pagamento} aoEscolher={mudar('forma_pagamento')} />
          <Campo rotulo="Dados para o pagamento" placeholder="Chave PIX ou banco, agência e conta" maxLength={300} value={c.dados_pagamento} onChangeText={mudar('dados_pagamento')} autoCapitalize="none" />
          <Campo rotulo="Observação" multiline maxLength={3000} value={c.observacao} onChangeText={mudar('observacao')} />
        </Cartao>
      </Secao>

      {id ? (
        <Texto variante="legenda" tom="fraco">
          Os documentos são anexados na ficha da rescisão.
        </Texto>
      ) : (
        <Secao titulo="Documentos (pode anexar depois)">
          <Cartao style={{ padding: 16, gap: 18 }}>
            {f.tipos_documento.map((t) => (
              <Anexos
                key={t.valor}
                rotulo={`${t.rotulo}${f.exigidos_envio.includes(t.valor) ? ' (exigido para enviar)' : ''}`}
                arquivos={docs[t.valor] ? [docs[t.valor]] : []}
                aoMudar={([a]) =>
                  setDocs(({ [t.valor]: _antigo, ...resto }) => (a ? { ...resto, [t.valor]: a } : resto))
                }
                maximo={1}
                extensoes={f.extensoes}
                maxMb={f.max_mb}
                cor={ROSA_RESCISAO}
              />
            ))}
          </Cartao>
        </Secao>
      )}
      {erro ? (
        <Texto variante="legenda" tom="perigo">
          {erro}
        </Texto>
      ) : null}
      <Botao titulo={id ? 'Salvar' : 'Lançar rescisão'} icone="save-outline" carregando={salvar.isPending} onPress={enviar} />
    </>
  );
}
