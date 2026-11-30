/**
 * Importar folhas de ponto (/folha-ponto/admin/importar/ do portal), pelas mesmas views da web:
 * - Individual: o PDF de uma pessoa escolhida (api_import_folha);
 * - PDF completo do mês: recorta por colaborador e cria/atualiza (api_process_full_pdf);
 * - Vários PDFs: casa cada colaborador por CPF/nome (api_bulk_import).
 */
import * as DocumentPicker from 'expo-document-picker';
import * as Clipboard from 'expo-clipboard';
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { COR_FOLHA } from '@/components/modulos/folha_ponto/pecas';
import { EscolhaEmChips } from '@/components/modulos/ponto/campos';
import { Alternar } from '@/components/modulos/ponto/folha';
import { SeletorTexto } from '@/components/modulos/ponto/gestao';
import { Faixa } from '@/components/modulos/ponto/pecas';
import { TelaModulo } from '@/components/modulos/comum';
import { Botao, Cartao, Segmentado, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useImportacao, useImportar } from '@/hooks/modulos/folha_ponto';
import { mensagemDoErro } from '@/services/api';
import type { ArquivoPdf, ModoImportacao, ResultadoImportacao } from '@/services/modulos/folha_ponto';

const COR_STATUS: Record<string, string> = { success: estado.sucesso, created: estado.sucesso, updated: estado.info, skip: estado.alerta, error: estado.perigo };

export default function ImportarFolhas() {
  const { data, isPending, isError, error, refetch } = useImportacao();
  const importar = useImportar();
  const [modo, setModo] = useState<ModoImportacao>('completo');
  const [mes, setMes] = useState('');
  const [ano, setAno] = useState('');
  const [usuario, setUsuario] = useState<number | null>(null);
  const [sobrescrever, setSobrescrever] = useState(false);
  const [periodicidade, setPeriodicidade] = useState('');
  const [arquivos, setArquivos] = useState<ArquivoPdf[]>([]);
  const [resultado, setResultado] = useState<ResultadoImportacao | null>(null);

  const mesEscolhido = mes || (data ? String(data.mes_atual) : '');
  const anoEscolhido = ano || (data ? String(data.ano_atual) : '');

  async function escolher() {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, type: 'application/pdf', multiple: modo === 'lote' });
    if (r.canceled) return;
    const novos = r.assets.map((a) => ({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/pdf' }));
    setArquivos(modo === 'lote' ? [...arquivos, ...novos] : novos.slice(0, 1));
    setResultado(null);
  }

  function enviar() {
    if (!arquivos.length) {
      Alert.alert('Importar', 'Escolha o PDF.');
      return;
    }
    if (modo === 'individual' && !usuario) {
      Alert.alert('Importar', 'Escolha o colaborador.');
      return;
    }
    importar.mutate(
      { modo, campos: { mes: Number(mesEscolhido), ano: Number(anoEscolhido), usuario, sobrescrever, periodicidade, arquivos } },
      {
        onSuccess: (r) => {
          setResultado(r);
          setArquivos([]);
        },
        onError: (e) => Alert.alert('Não deu para importar', mensagemDoErro(e)),
      },
    );
  }

  return (
    <TelaModulo titulo="Importar folhas" subtitulo="PDF do cartão de ponto" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()}>
      {data ? (
        <>
          <Segmentado
            opcoes={[
              { valor: 'completo', rotulo: 'PDF do mês' },
              { valor: 'lote', rotulo: 'Vários PDFs' },
              { valor: 'individual', rotulo: 'Uma pessoa' },
            ]}
            valor={modo}
            aoMudar={(v) => {
              setModo(v);
              setArquivos([]);
              setResultado(null);
            }}
          />
          <Texto variante="legenda" tom="suave">
            {modo === 'completo'
              ? 'O PDF completo do mês: o portal recorta a página de cada colaborador e cria ou atualiza a folha (reimportar o mês é seguro).'
              : modo === 'lote'
                ? 'Vários PDFs (cada um com um ou mais colaboradores): cada pessoa é encontrada pelo CPF ou pelo nome.'
                : 'O PDF de uma pessoa só, escolhida aqui.'}
          </Texto>
          <Cartao style={{ padding: 16, gap: 12 }}>
            <View className="flex-row gap-3">
              <View className="flex-1">
                <SeletorTexto rotulo="Mês" opcoes={data.meses.map((m) => ({ valor: String(m.valor), nome: m.rotulo }))} valor={mesEscolhido} aoEscolher={setMes} todos={null} />
              </View>
              <View className="flex-1">
                <SeletorTexto rotulo="Ano" opcoes={data.anos.map((a) => ({ valor: String(a), nome: String(a) }))} valor={anoEscolhido} aoEscolher={setAno} todos={null} />
              </View>
            </View>
            {modo === 'individual' ? (
              <Seletor rotulo="Colaborador" placeholder="Escolha quem" itens={data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={usuario} aoEscolher={setUsuario} />
            ) : null}
            {modo === 'lote' ? (
              <EscolhaEmChips
                rotulo="Periodicidade"
                opcoes={[
                  { valor: '', rotulo: 'Automática' },
                  { valor: 'mensal', rotulo: 'Mensal (assinável)' },
                  { valor: 'semanal', rotulo: 'Semanal (prévia)' },
                ]}
                valor={periodicidade}
                aoEscolher={setPeriodicidade}
              />
            ) : null}
            {modo !== 'completo' ? <Alternar rotulo="Sobrescrever a folha que já existe (desfaz a assinatura)" valor={sobrescrever} aoMudar={setSobrescrever} /> : null}
            <Botao titulo={arquivos.length ? 'Trocar / adicionar PDF' : 'Escolher o PDF'} icone="document-attach-outline" variante="secundario" onPress={() => void escolher()} />
            {arquivos.map((a) => (
              <Texto key={a.uri} variante="legenda" tom="suave" numberOfLines={1}>
                • {a.nome}
              </Texto>
            ))}
            <Botao titulo="Importar" icone="cloud-upload-outline" carregando={importar.isPending} desativado={!arquivos.length} onPress={enviar} />
            {importar.isPending ? (
              <Texto variante="legenda" tom="fraco" className="text-center">
                Lendo o PDF… o mês inteiro pode levar alguns minutos.
              </Texto>
            ) : null}
          </Cartao>
          {resultado ? <Resultado r={resultado} /> : null}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Resultado({ r }: { r: ResultadoImportacao }) {
  const naoAchados = r.unmatched ?? [];
  return (
    <Cartao style={{ padding: 16, gap: 10 }}>
      <Texto variante="titulo3" style={{ color: COR_FOLHA }}>
        {r.message ?? (r.success_count != null ? `${r.success_count} de ${r.total ?? 0} importada(s)` : 'Importação concluída')}
      </Texto>
      {(r.results ?? []).map((x, i) => (
        <View key={`${x.message}-${i}`} className="flex-row items-start gap-2">
          <Selo texto={x.status} cor={COR_STATUS[x.status] ?? '#6B7280'} ponto={false} />
          <Texto variante="legenda" tom="suave" className="flex-1">
            {x.file ? `${x.file}: ` : ''}
            {x.message}
          </Texto>
        </View>
      ))}
      {naoAchados.length ? (
        <>
          <Faixa icone="person-remove-outline" texto={`${naoAchados.length} nome(s) do PDF sem cadastro no portal.`} cor={estado.alerta} />
          {naoAchados.map((n, i) => (
            <Texto key={`${n.nome_pdf}-${i}`} variante="legenda" tom="suave" selectable>
              {n.nome_pdf}
              {n.cpf ? ` · CPF ${n.cpf}` : ''}
            </Texto>
          ))}
          <Botao
            titulo="Copiar a lista"
            icone="copy-outline"
            variante="fantasma"
            tamanho="sm"
            onPress={() => {
              void Clipboard.setStringAsync(naoAchados.map((n) => `${n.nome_pdf};${n.cpf ?? ''}`).join('\n'));
              Alert.alert('Copiado', 'Lista de nomes sem cadastro copiada.');
            }}
          />
        </>
      ) : null}
    </Cartao>
  );
}
