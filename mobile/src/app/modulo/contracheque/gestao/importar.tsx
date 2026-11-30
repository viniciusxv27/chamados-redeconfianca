import { useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { Alert, ScrollView, View } from 'react-native';

import { type ArquivoLocal, compartilharPlanilha, escolherPdfs, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { BarraDetalhe, Botao, CabecalhoGrande, Cartao, Icone, Selo, Tela, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca } from '@/constants/theme';
import { useAcaoContracheque, usePainelContracheque, usePessoasContracheque } from '@/hooks/modulos/contracheque';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { contrachequeAdmin, type ResultadoImportacao } from '@/services/modulos/contracheque';
import { tamanhoArquivo } from '@/utils/formatar';

type Modo = 'lote' | 'um' | 'mes' | 'informes';

const MODOS: { valor: Modo; rotulo: string }[] = [
  { valor: 'lote', rotulo: 'Vários PDFs' },
  { valor: 'um', rotulo: 'Um holerite' },
  { valor: 'mes', rotulo: 'Mês inteiro' },
  { valor: 'informes', rotulo: 'Informes' },
];

const EXPLICA: Record<Modo, string> = {
  lote: 'Um PDF por pessoa ou um PDF com várias páginas: cada holerite é casado pelo CPF ou pelo nome. Quem já tem holerite no mês é pulado.',
  um: 'Escolha a pessoa: os valores são lidos do PDF e o nome do PDF é ignorado.',
  mes: 'O PDF completo do mês: recorta por funcionário, cria o que falta e ATUALIZA o que já existe (a assinatura antiga deixa de valer).',
  informes: 'PDF(s) dos informes de rendimentos: cada página é casada pelo nome. Quem já tem informe no ano é pulado.',
};

const COR: Record<string, string> = { success: estado.sucesso, created: estado.sucesso, updated: estado.info, skip: estado.alerta, error: estado.perigo };

/** Importar holerites e informes (contracheque/admin_import.html e admin_income_import.html). */
export default function ImportarContracheques() {
  const { modo: inicial } = useLocalSearchParams<{ modo?: Modo }>();
  const [modo, setModo] = useState<Modo>(inicial ?? 'lote');
  const painel = usePainelContracheque();
  const pessoas = usePessoasContracheque(modo === 'um');
  const [mesEscolhido, setMes] = useState<number | null>(null);
  const [anoEscolhido, setAno] = useState<number | null>(null);
  // Sem escolha, o mês corrente.
  const mes = mesEscolhido ?? new Date().getMonth() + 1;
  const ano = anoEscolhido ?? painel.data?.ano_atual ?? null;
  const [pessoa, setPessoa] = useState<number | null>(null);
  const [arquivos, setArquivos] = useState<ArquivoLocal[]>([]);
  const [resultado, setResultado] = useState<ResultadoImportacao | null>(null);
  const cores = useCores();

  const enviar = useAcaoContracheque(async () => {
    if (modo === 'informes') return contrachequeAdmin.importarInformes(arquivos);
    if (mes == null || ano == null) throw new Error('Escolha o mês e o ano.');
    if (modo === 'um') return contrachequeAdmin.importarUm(pessoa ?? 0, mes, ano, arquivos[0]!);
    if (modo === 'mes') return contrachequeAdmin.reimportarMes(mes, ano, arquivos[0]!);
    return contrachequeAdmin.importarLote(mes, ano, arquivos);
  });

  async function escolher() {
    const lista = await escolherPdfs(modo === 'lote' || modo === 'informes');
    if (lista) setArquivos(lista);
  }

  function importar() {
    if (!arquivos.length) return Alert.alert('Importar', 'Escolha o PDF.');
    if (modo === 'um' && !pessoa) return Alert.alert('Importar', 'Escolha a pessoa.');
    setResultado(null);
    enviar.mutate(undefined, {
      onSuccess: (r) => {
        setResultado(r);
        setArquivos([]);
      },
      onError: (e) => Alert.alert('Não deu para importar', mensagemDoErro(e)),
    });
  }

  const trocarModo = (m: Modo) => {
    setModo(m);
    setArquivos([]);
    setResultado(null);
  };

  return (
    <Tela>
      <BarraDetalhe />
      <ScrollView contentContainerStyle={{ paddingBottom: 60 }} keyboardShouldPersistTaps="handled">
        <CabecalhoGrande titulo="Importar" subtitulo="Contracheques e informes" />
        <View style={{ paddingHorizontal: 20, gap: 16 }}>
          <Pilulas opcoes={MODOS} valor={modo} aoMudar={trocarModo} />
          <Cartao style={{ padding: 16, flexDirection: 'row', gap: 10 }}>
            <Icone nome="information-circle-outline" tamanho={20} cor={marca[500]} />
            <Texto variante="legenda" tom="suave" className="flex-1">
              {EXPLICA[modo]}
            </Texto>
          </Cartao>

          {modo !== 'informes' ? (
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Seletor rotulo="Mês" placeholder="Mês" itens={(painel.data?.meses ?? []).map((m) => ({ id: m.valor, nome: m.rotulo }))} valor={mes} aoEscolher={setMes} />
              </View>
              <View style={{ width: 120 }}>
                <Seletor rotulo="Ano" placeholder="Ano" itens={(painel.data?.anos_importacao ?? []).map((a) => ({ id: a, nome: String(a) }))} valor={ano} aoEscolher={setAno} />
              </View>
            </View>
          ) : null}

          {modo === 'um' ? (
            <Seletor
              rotulo="Pessoa"
              placeholder={pessoas.isPending ? 'Carregando…' : 'Escolha quem recebe'}
              itens={(pessoas.data ?? []).map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))}
              valor={pessoa}
              aoEscolher={setPessoa}
              carregando={pessoas.isPending}
            />
          ) : null}

          <Cartao style={{ padding: 16, gap: 10 }}>
            {arquivos.length ? (
              arquivos.map((a, i) => (
                <View key={`${a.uri}-${i}`} className="flex-row items-center gap-2">
                  <Icone nome="document-outline" tamanho={18} cor={cores.texto2} />
                  <Texto variante="legenda" className="flex-1" numberOfLines={1}>
                    {a.nome}
                  </Texto>
                  {typeof a.tamanho === 'number' ? (
                    <Texto variante="legenda" tom="fraco">
                      {tamanhoArquivo(a.tamanho)}
                    </Texto>
                  ) : null}
                </View>
              ))
            ) : (
              <Texto variante="legenda" tom="suave">
                {modo === 'lote' || modo === 'informes' ? 'Nenhum PDF escolhido (pode escolher vários).' : 'Nenhum PDF escolhido.'}
              </Texto>
            )}
            <Botao titulo={arquivos.length ? 'Trocar PDF' : 'Escolher PDF'} icone="attach-outline" variante="secundario" onPress={() => void escolher()} />
          </Cartao>

          <Botao titulo="Importar" icone="cloud-upload-outline" tamanho="lg" carregando={enviar.isPending} desativado={!arquivos.length} onPress={importar} />
          {enviar.isPending ? (
            <Texto variante="legenda" tom="fraco" className="text-center">
              Lendo os PDFs no servidor. Pode levar alguns minutos com o mês inteiro.
            </Texto>
          ) : null}

          {resultado ? <Resultado r={resultado} /> : null}
        </View>
      </ScrollView>
    </Tela>
  );
}

function Resultado({ r }: { r: ResultadoImportacao }) {
  return (
    <View className="gap-3">
      <Cartao style={{ padding: 16, gap: 6, borderColor: estado.sucesso }}>
        <Texto variante="corpoForte">{r.mensagem}</Texto>
        {r.leu_valores === false ? (
          <Texto variante="legenda" tom="suave">
            Não deu para ler os valores do PDF: o holerite entrou só com o arquivo.
          </Texto>
        ) : null}
      </Cartao>
      {r.nao_encontrados.length ? (
        <Cartao style={{ padding: 16, gap: 8 }}>
          <Texto variante="corpoForte">{`${r.nao_encontrados.length} sem cadastro no portal`}</Texto>
          {r.nao_encontrados.map((n, i) => (
            <Texto key={`${n.nome}-${i}`} variante="legenda" tom="suave" selectable>
              {`${n.nome}${n.cpf ? ` · CPF ${n.cpf}` : ''}`}
            </Texto>
          ))}
          {r.planilha_nao_encontrados ? (
            <Botao titulo="Baixar planilha" icone="download-outline" tamanho="sm" variante="secundario" onPress={() => void compartilharPlanilha(r.planilha_nao_encontrados!, 'nao_encontrados.xlsx')} />
          ) : null}
        </Cartao>
      ) : null}
      {r.resultados.map((x, i) => (
        <View key={i} className="flex-row items-start gap-2">
          <Selo texto={x.situacao_nome} cor={COR[x.situacao] ?? estado.info} />
          <Texto variante="legenda" className="flex-1">
            {x.mensagem}
          </Texto>
        </View>
      ))}
    </View>
  );
}
