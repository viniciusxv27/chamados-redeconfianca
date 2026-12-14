/** Abas e filtros da auditoria — os mesmos na lista e no painel (templates/auditoria_sap/_filtros.html e _grupos.html). */
import { useState } from 'react';
import { View } from 'react-native';

import { CampoData, dataDoIso, Folha, isoDaData, Pilulas } from '@/components/modulos/mercadinho/formulario';
import { Botao, Campo, Texto } from '@/components/ui';
import type { EscolhasAuditoria, FiltroAuditoria } from '@/services/modulos/sap';
import { reais } from '@/utils/dinheiro';
import { dataHora } from '@/utils/formatar';

import { AvisoSap, SeletorTexto } from './pecas';

type Escolhas = Partial<EscolhasAuditoria>;

export function FiltrosAuditoria({
  filtro,
  aoMudar,
  escolhas,
  texto,
  aoDigitar,
  painel,
}: {
  filtro: FiltroAuditoria;
  aoMudar: (f: FiltroAuditoria) => void;
  escolhas: Escolhas | undefined;
  texto: string;
  aoDigitar: (t: string) => void;
  painel?: boolean;
}) {
  const [aberta, setAberta] = useState(false);
  const aplicado = escolhas?.filtros;
  const grupo = filtro.grupo ?? aplicado?.grupo ?? (painel ? 'todos' : 'serial');
  const naoSap = escolhas?.grupos?.find((g) => g.valor === 'nao_sap');
  // O mês é o próprio período; os outros filtros contam no botão.
  const ligados = [filtro.tipo, filtro.loja, filtro.situacao && filtro.situacao !== 'abertas', filtro.presenca && filtro.presenca !== 'na', filtro.comparacao, filtro.ordem && filtro.ordem !== 'recente', filtro.de || filtro.ate].filter(Boolean).length;

  return (
    <View style={{ gap: 12 }}>
      <Pilulas
        opcoes={[
          ...(painel || grupo === 'todos' ? [{ valor: 'todos', rotulo: `Todos (${escolhas?.total_grupos ?? '…'})` }] : []),
          ...(escolhas?.grupos ?? []).map((g) => ({ valor: g.valor, rotulo: `${g.rotulo} (${g.n})` })),
        ]}
        valor={grupo}
        aoMudar={(g) => aoMudar({ ...filtro, grupo: g, tipo: undefined })}
      />
      {naoSap?.n && grupo === 'nao_sap' ? (
        <Texto variante="legenda" tom="suave">
          {`${naoSap.vendas} venda(s) lançadas no Vivo GO e não no SAP · ${reais(naoSap.valor_vendas)}`}
        </Texto>
      ) : null}
      <Campo icone="search" placeholder="Venda, cliente, CPF, serial, nota, produto…" value={texto} onChangeText={aoDigitar} autoCorrect={false} autoCapitalize="none" clearButtonMode="while-editing" />
      <View className="flex-row items-center gap-3">
        <Texto variante="corpoForte" className="flex-1">
          {escolhas?.periodo ?? '…'}
        </Texto>
        <Botao titulo={ligados ? `Filtros (${ligados})` : 'Filtros'} icone="options-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => setAberta(true)} />
      </View>
      {escolhas?.abertas_antes ? (
        <AvisoSap
          icone="time-outline"
          texto={`Há ${escolhas.abertas_antes} divergência(s) ainda aberta(s) de meses anteriores. Ver todas`}
          onPress={() => aoMudar({ grupo: painel ? 'todos' : grupo, mes: 'todos', situacao: 'abertas', loja: filtro.loja })}
        />
      ) : null}
      <FolhaFiltros
        key={String(aberta)}
        aberta={aberta}
        filtro={filtro}
        escolhas={escolhas}
        painel={painel}
        aoFechar={() => setAberta(false)}
        aoAplicar={(f) => {
          aoMudar(f);
          setAberta(false);
        }}
      />
    </View>
  );
}

function FolhaFiltros({ aberta, filtro, escolhas, painel, aoFechar, aoAplicar }: { aberta: boolean; filtro: FiltroAuditoria; escolhas: Escolhas | undefined; painel?: boolean; aoFechar: () => void; aoAplicar: (f: FiltroAuditoria) => void }) {
  const [f, setF] = useState(filtro);
  const [de, setDe] = useState(dataDoIso(filtro.de));
  const [ate, setAte] = useState(dataDoIso(filtro.ate));
  const mudar = (parte: FiltroAuditoria) => setF((x) => ({ ...x, ...parte }));
  const livre = !!(isoDaData(de) || isoDaData(ate));

  return (
    <Folha aberta={aberta} titulo="Filtros" aoFechar={aoFechar}>
      <SeletorTexto
        rotulo="Mês"
        opcoes={escolhas?.meses ?? []}
        valor={livre ? undefined : (f.mes ?? escolhas?.filtros?.mes)}
        aoMudar={(mes) => {
          mudar({ mes });
          setDe('');
          setAte('');
        }}
      />
      <CampoData rotulo="Ou de" valor={de} aoMudar={setDe} atalhos={[]} />
      <CampoData rotulo="Até" valor={ate} aoMudar={setAte} atalhos={[]} />
      <SeletorTexto rotulo="Tipo do erro" todos="Todos" opcoes={escolhas?.tipos ?? []} valor={f.tipo} aoMudar={(tipo) => mudar({ tipo })} />
      <SeletorTexto rotulo="Loja" todos="Todas" opcoes={escolhas?.lojas ?? []} valor={f.loja} aoMudar={(loja) => mudar({ loja })} />
      {painel ? null : <SeletorTexto rotulo="Situação" opcoes={escolhas?.situacoes ?? []} valor={f.situacao ?? 'abertas'} aoMudar={(situacao) => mudar({ situacao })} />}
      <SeletorTexto rotulo="Divergência em" todos="Qualquer uma" opcoes={escolhas?.comparacoes ?? []} valor={f.comparacao} aoMudar={(comparacao) => mudar({ comparacao })} />
      {painel ? null : <SeletorTexto rotulo="No SAP" opcoes={escolhas?.presencas ?? []} valor={f.presenca ?? 'na'} aoMudar={(presenca) => mudar({ presenca })} />}
      {painel ? null : <SeletorTexto rotulo="Ordenar por" opcoes={escolhas?.ordens ?? []} valor={f.ordem ?? 'recente'} aoMudar={(ordem) => mudar({ ordem })} />}
      <Botao titulo="Aplicar" onPress={() => aoAplicar({ ...f, de: isoDaData(de) || undefined, ate: isoDaData(ate) || undefined, mes: livre ? undefined : f.mes })} />
      <Botao titulo="Limpar os filtros" variante="fantasma" onPress={() => aoAplicar({ grupo: filtro.grupo })} />
    </Folha>
  );
}

/** O que a web explica embaixo dos filtros: o que ficou de fora e de quando são os dados. */
export function RodapeAuditoria({ escolhas }: { escolhas: Escolhas | undefined }) {
  if (!escolhas?.filtros) return null;
  const { ultima, serial_tirados: tirados, limite_desprezivel: limite } = escolhas;
  return (
    <View style={{ gap: 4 }}>
      <Texto variante="legenda" tom="fraco">
        {`Divergências de valor abaixo de ${reais(limite)} são desconsideradas.${tirados ? ` ${tirados} linha(s) com possível erro de serial ficaram de fora: o D-1 concilia.` : ''}`}
      </Texto>
      <Texto variante="legenda" tom="fraco">
        {ultima
          ? `Última leitura do SAP em ${dataHora(ultima.quando)}${ultima.por ? ` por ${ultima.por}` : ''}: ${ultima.total} linhas (${ultima.novas} novas, ${ultima.atualizadas} alteradas, ${ultima.sumiram} que saíram).${ultima.erro ? ' A leitura falhou.' : ''}`
          : 'O SAP ainda não foi lido.'}
      </Texto>
    </View>
  );
}
