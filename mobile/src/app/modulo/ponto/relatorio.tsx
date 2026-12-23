/**
 * Relatório de ponto (/ponto/relatorio/ do portal): uma linha por pessoa e dia com a pendência em
 * texto (tangerino/pendencias.py), filtros de período, loja e pessoa, e o mesmo Excel da web.
 */
import { useState } from 'react';
import { Alert, View } from 'react-native';

import { CampoData, dataDoIso, isoDaData } from '@/components/modulos/ponto/campos';
import { Alternar } from '@/components/modulos/ponto/folha';
import { Numero, SeletorTexto } from '@/components/modulos/ponto/gestao';
import { diaPorExtenso, Faixa, isoDoDia } from '@/components/modulos/ponto/pecas';
import { abrirArquivo, TelaModulo } from '@/components/modulos/comum';
import { NomeColaborador } from '@/components/modulos/usuarios/nome-colaborador';
import { Botao, Cartao, Entrada, EstadoVazio, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado } from '@/constants/theme';
import { useRelatorioPonto } from '@/hooks/modulos/ponto';
import type { FiltrosRelatorio, LinhaRelatorio } from '@/services/modulos/ponto';

function inicioDoMes() {
  const d = new Date();
  return isoDoDia(new Date(d.getFullYear(), d.getMonth(), 1));
}

export default function RelatorioPonto() {
  const [filtros, setFiltros] = useState<FiltrosRelatorio>({ de: inicioDoMes(), ate: isoDoDia(new Date()) });
  const [de, setDe] = useState(dataDoIso(filtros.de));
  const [ate, setAte] = useState(dataDoIso(filtros.ate));
  const [setor, setSetor] = useState('');
  const [usuario, setUsuario] = useState<number | null>(null);
  const [pendencias, setPendencias] = useState(false);
  const { data, isPending, isError, error, refetch, isRefetching, isFetching } = useRelatorioPonto(filtros);

  function aplicar() {
    const isoDe = isoDaData(de);
    const isoAte = isoDaData(ate);
    if (!isoDe || !isoAte) {
      Alert.alert('Período', 'Informe as duas datas (DD/MM/AAAA).');
      return;
    }
    setFiltros({ de: isoDe, ate: isoAte, setor: setor ? Number(setor) : null, usuario, pendencias });
  }

  return (
    <TelaModulo titulo="Relatório de ponto" subtitulo="Batidas e pendências por dia" carregando={isPending} erro={isError ? error : undefined} aoAtualizar={() => void refetch()} atualizando={isRefetching}>
      <Cartao style={{ padding: 16, gap: 12 }}>
        <View className="flex-row gap-3">
          <View className="flex-1">
            <CampoData rotulo="De" valor={de} aoMudar={setDe} atalhos={false} />
          </View>
          <View className="flex-1">
            <CampoData rotulo="Até" valor={ate} aoMudar={setAte} atalhos={false} />
          </View>
        </View>
        {data ? (
          <>
            {data.setores.length > 1 ? <SeletorTexto rotulo="Loja / setor" opcoes={data.setores.map((s) => ({ valor: String(s.id), nome: s.nome }))} valor={setor} aoEscolher={(v) => { setSetor(v); setUsuario(null); }} todos="Todas as lojas" /> : null}
            <Seletor rotulo="Pessoa" placeholder="Todas as pessoas" itens={data.pessoas.map((p) => ({ id: p.id, nome: p.nome, detalhe: p.detalhe ?? undefined }))} valor={usuario} aoEscolher={setUsuario} />
          </>
        ) : null}
        <Alternar rotulo="Só os dias com pendência" valor={pendencias} aoMudar={setPendencias} />
        <View className="flex-row gap-2">
          <View className="flex-1">
            <Botao titulo="Aplicar" icone="filter" carregando={isFetching && !isPending} onPress={aplicar} />
          </View>
          {usuario || setor ? (
            <Botao titulo="Limpar" variante="fantasma" larguraTotal={false} onPress={() => { setSetor(''); setUsuario(null); }} />
          ) : null}
        </View>
      </Cartao>

      {data ? (
        <>
          {data.filtros.encurtado ? <Faixa icone="information-circle-outline" texto={`O período foi encurtado para ${data.maximo_de_dias} dias.`} cor={estado.info} /> : null}
          {data.aviso.erro ? <Faixa icone="cloud-offline-outline" texto={data.aviso.erro} cor={estado.alerta} /> : null}
          <View className="flex-row flex-wrap gap-3">
            <Numero rotulo="Dias" valor={data.resumo.dias} />
            <Numero rotulo="Pessoas" valor={data.resumo.pessoas} />
            <Numero rotulo="Com pendência" valor={data.resumo.com_pendencia} cor={data.resumo.com_pendencia ? estado.alerta : undefined} />
            <Numero rotulo="Sem batida" valor={data.resumo.sem_batida} cor={data.resumo.sem_batida ? estado.perigo : undefined} />
            <Numero rotulo="Previsto" valor={data.resumo.previsto} />
            <Numero rotulo="Trabalhado" valor={data.resumo.trabalhado} />
          </View>
          <Botao titulo="Baixar o Excel completo" icone="download-outline" variante="secundario" onPress={() => void abrirArquivo(data.excel, `ponto-${data.filtros.de}-a-${data.filtros.ate}.xlsx`)} />
          {data.limitado ? (
            <Texto variante="legenda" tom="fraco" className="text-center">
              Mostrando {data.linhas.length} de {data.total_linhas} linhas. O Excel traz todas.
            </Texto>
          ) : null}
          {data.linhas.length ? (
            data.linhas.map((l, i) => (
              <Entrada key={`${l.usuario_id}-${l.data}`} indice={i < 6 ? i : 0}>
                <Linha linha={l} />
              </Entrada>
            ))
          ) : (
            <EstadoVazio icone="document-text-outline" titulo="Nada no período" texto="Ajuste os filtros e aplique de novo." />
          )}
        </>
      ) : null}
    </TelaModulo>
  );
}

function Linha({ linha }: { linha: LinhaRelatorio }) {
  return (
    <Cartao style={{ padding: 14, gap: 6 }}>
      <View className="flex-row items-center gap-2">
        <View className="flex-1">
          <NomeColaborador id={linha.usuario_id} nome={linha.nome} variante="corpoForte" numberOfLines={1} />
          <Texto variante="legenda" tom="fraco" numberOfLines={1} style={{ textTransform: 'capitalize' }}>
            {diaPorExtenso(linha.data)} · {linha.loja}
          </Texto>
        </View>
        {linha.tem_pendencia ? <Selo texto="Pendência" cor={estado.alerta} /> : <Selo texto="Ok" cor={estado.sucesso} />}
      </View>
      <Texto variante="legenda" tom="suave" style={{ fontVariant: ['tabular-nums'] }}>
        {linha.batidas.map((b) => b || '—').join('  ·  ')}
        {linha.extras.length ? `  (+${linha.extras.length})` : ''}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        Previsto {linha.previsto || '—'} · trabalhado {linha.trabalhado || '—'}
        {linha.intervalo ? ` · intervalo ${linha.intervalo}` : ''}
        {linha.horas_extras && linha.horas_extras !== '00:00' ? ` · extras ${linha.horas_extras}` : ''}
      </Texto>
      {linha.pendencias.map((p) => (
        <Texto key={p} variante="legenda" style={{ color: estado.alerta }}>
          • {p}
        </Texto>
      ))}
    </Cartao>
  );
}
