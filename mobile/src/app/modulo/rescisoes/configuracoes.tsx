import { useState } from 'react';
import { Alert, View } from 'react-native';

import { Alternar, Secao } from '@/components/modulos/cartoes/pecas';
import { mensagemDoErro, TelaModulo } from '@/components/modulos/comum';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Botao, Campo, Cartao, Chip, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { useConfiguracoesRescisoes, useGravarRescisao } from '@/hooks/modulos/rescisoes';
import { type Configuracoes, type Configurar, type PrazosConfig, rescisoes } from '@/services/modulos/rescisoes';

const alternarItem = <T,>(lista: T[], x: T) => (lista.includes(x) ? lista.filter((y) => y !== x) : [...lista, x]);

/** Prazos internos, documentos exigidos e quem usa o módulo (/rescisoes/configuracoes/): só o SUPERADMIN. */
export default function ConfiguracoesRescisoes() {
  const { data, isPending, error, refetch, isRefetching } = useConfiguracoesRescisoes();
  const gravar = useGravarRescisao(rescisoes.configurar);
  const salvar = (corpo: Configurar, depois?: () => void) =>
    gravar.mutate(corpo, {
      onSuccess: (r) => {
        depois?.();
        Alert.alert('Pronto', r.mensagem);
      },
      onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)),
    });
  return (
    <TelaModulo titulo="Prazos e acessos" subtitulo="Rescisões" carregando={isPending} erro={data ? undefined : error} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      {data ? (
        <>
          <Prazos c={data} salvando={gravar.isPending} aoSalvar={salvar} />
          <Acessos c={data} salvando={gravar.isPending} aoSalvar={salvar} />
        </>
      ) : null}
    </TelaModulo>
  );
}

type Props = { c: Configuracoes; salvando: boolean; aoSalvar: (c: Configurar, depois?: () => void) => void };
const NUMEROS: { campo: Exclude<keyof PrazosConfig, 'antecipar_dia_util'>; rotulo: string }[] = [
  { campo: 'dias_envio_dp', rotulo: 'Dias para o DP enviar' },
  { campo: 'antecedencia_contas_pagar', rotulo: 'Antecedência para o Contas a Pagar (dias)' },
  { campo: 'dias_alerta', rotulo: 'Avisar quando faltar (dias)' },
  { campo: 'aprovacoes_necessarias', rotulo: 'Aprovações necessárias' },
];

function Prazos({ c, salvando, aoSalvar }: Props) {
  const [n, setN] = useState(() => Object.fromEntries(NUMEROS.map(({ campo }) => [campo, String(c.prazos[campo])])) as Record<string, string>);
  const [antecipar, setAntecipar] = useState(c.prazos.antecipar_dia_util);
  const [envio, setEnvio] = useState(c.docs_envio);
  const [fim, setFim] = useState(c.docs_encerramento);

  const numero = (campo: keyof PrazosConfig) => (n[campo] === '' ? Number(c.prazos[campo]) : Number(n[campo]));
  return (
    <Secao titulo="Prazos e documentos">
      <Cartao style={{ padding: 16, gap: 14 }}>
        <Texto variante="legenda" tom="suave">
          {`Prazos da lei, que não mudam: pagar em até ${c.legais.pagamento} dias e eSocial em até ${c.legais.esocial} dias do desligamento.`}
        </Texto>
        {NUMEROS.map(({ campo, rotulo }) => (
          <Campo key={campo} rotulo={rotulo} keyboardType="number-pad" maxLength={2} value={n[campo]} onChangeText={(v) => setN((x) => ({ ...x, [campo]: v.replace(/\D/g, '') }))} />
        ))}
        <Alternar rotulo="Antecipar para o dia útil" valor={antecipar} aoMudar={setAntecipar} ajuda="Prazo legal em fim de semana ou feriado nacional passa para o dia útil anterior." />
        <Documentos titulo="Exigidos para enviar à aprovação" c={c} valor={envio} aoMudar={setEnvio} />
        <Documentos titulo="Exigidos para encerrar" c={c} valor={fim} aoMudar={setFim} />
        <Botao
          titulo="Salvar prazos"
          icone="save-outline"
          carregando={salvando}
          onPress={() =>
            aoSalvar({
              o_que: 'prazos',
              dias_envio_dp: numero('dias_envio_dp'),
              antecedencia_contas_pagar: numero('antecedencia_contas_pagar'),
              dias_alerta: numero('dias_alerta'),
              aprovacoes_necessarias: numero('aprovacoes_necessarias'),
              antecipar_dia_util: antecipar,
              docs_envio: envio,
              docs_encerramento: fim,
            })
          }
        />
      </Cartao>
    </Secao>
  );
}

function Documentos({ titulo, c, valor, aoMudar }: { titulo: string; c: Configuracoes; valor: string[]; aoMudar: (v: string[]) => void }) {
  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave">
        {titulo}
      </Texto>
      <View className="flex-row flex-wrap gap-2">
        {c.tipos_documento.map((t) => (
          <Chip key={t.valor} rotulo={t.rotulo} ativo={valor.includes(t.valor)} onPress={() => aoMudar(alternarItem(valor, t.valor))} />
        ))}
      </View>
    </View>
  );
}

function Acessos({ c, salvando, aoSalvar }: Props) {
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [papel, setPapel] = useState(c.papeis[0]?.valor ?? '');
  const [lojas, setLojas] = useState<number[]>([]);
  const gestor = papel === 'GESTOR';

  /** Escolher quem já tem acesso traz o papel e as lojas de hoje, para mudar sem perder nada. */
  function escolher(id: number) {
    const atual = c.acessos.find((a) => a.pessoa.id === id);
    setPessoa(id);
    if (atual) {
      setPapel(atual.papel);
      setLojas(atual.lojas.map((l) => l.id));
    } else setLojas([]);
  }

  return (
    <Secao titulo="Quem usa o módulo">
      <Cartao style={{ padding: 16, gap: 14 }}>
        <Seletor rotulo="Pessoa" placeholder="Escolha" itens={c.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.setor ?? undefined }))} valor={pessoa} aoEscolher={escolher} />
        <EscolhaEmChips rotulo="Papel" opcoes={c.papeis} valor={papel} aoEscolher={setPapel} />
        {gestor ? (
          <>
            <Seletor rotulo="Lojas da alçada" placeholder={lojas.length ? 'Adicionar outra loja' : 'Todas as lojas'} itens={c.filiais.filter((f) => !lojas.includes(f.id))} valor={null} aoEscolher={(id) => setLojas((x) => alternarItem(x, id))} />
            <Texto variante="legenda" tom="fraco">
              {lojas.length ? 'Toque na loja para tirar.' : 'Sem nenhuma loja marcada, o gestor vê as rescisões de todas.'}
            </Texto>
            <View className="flex-row flex-wrap gap-2">
              {c.filiais
                .filter((f) => lojas.includes(f.id))
                .map((f) => (
                  <Chip key={f.id} rotulo={f.nome} ativo onPress={() => setLojas((x) => alternarItem(x, f.id))} />
                ))}
            </View>
          </>
        ) : null}
        <Botao titulo="Salvar acesso" icone="person-add-outline" desativado={!pessoa || !papel} carregando={salvando} onPress={() => pessoa && aoSalvar({ o_que: 'acesso', user: pessoa, papel, lojas: gestor ? lojas : [] }, () => (setPessoa(null), setLojas([])))} />
      </Cartao>
      {c.acessos.map((a) => (
        <Cartao key={a.id} style={{ padding: 14 }}>
          <View className="flex-row items-center gap-3">
            <View className="flex-1">
              <Texto variante="corpoForte">{a.pessoa.nome}</Texto>
              <Texto variante="legenda" tom="suave">
                {`${a.papel_nome}${a.papel === 'GESTOR' ? ` · ${a.lojas.map((l) => l.nome).join(', ') || 'todas as lojas'}` : ''}`}
              </Texto>
            </View>
            <Botao
              titulo="Tirar"
              variante="fantasma"
              tamanho="sm"
              larguraTotal={false}
              onPress={() =>
                Alert.alert('Tirar o acesso?', `${a.pessoa.nome} deixa de ver as rescisões.`, [
                  { text: 'Cancelar', style: 'cancel' },
                  { text: 'Tirar', style: 'destructive', onPress: () => aoSalvar({ o_que: 'remover', acesso: a.id }) },
                ])
              }
            />
          </View>
        </Cartao>
      ))}
    </Secao>
  );
}
