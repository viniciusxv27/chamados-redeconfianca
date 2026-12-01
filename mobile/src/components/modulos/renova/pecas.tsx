/** Peças do módulo Vini Renova: cores, cartão da avaliação, selos e a escolha OK / observação / não. */
import { type Href, router } from 'expo-router';
import { View } from 'react-native';

import { Cartao, Icone, Pressionavel, Selo, Texto } from '@/components/ui';
import { estado, fontes, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Opcao, RenovaResumo } from '@/services/modulos/renova';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';

export const ROXO_RENOVA = '#7E22CE';

/** A cor de cada situação (o mesmo sentido das pílulas da web: espera, a caminho, chegou, problema). */
export const COR_SITUACAO: Record<string, string> = {
  APROVACAO: estado.alerta,
  A_CAMINHO: estado.info,
  CHEGOU: estado.sucesso,
  NAO_CHEGOU: estado.perigo,
  REPROVADA: '#6B7280',
};

export const COR_PADRAO: Record<string, string> = { A: estado.sucesso, B: estado.info, C: estado.alerta, D: estado.perigo };

/** Cor da resposta de um item do checklist. */
export function corDaResposta(valor: string | null | undefined) {
  if (valor === 'OK') return estado.sucesso;
  if (valor === 'OBS') return estado.alerta;
  if (valor === 'NAO') return estado.perigo;
  return '#6B7280';
}

export function dataBr(iso: string | null | undefined) {
  if (!iso) return '—';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return d && m && a ? `${d}/${m}/${a}` : iso;
}

export function irPara(rota: string) {
  router.push(rota as Href);
}

export function SeloPadrao({ padrao }: { padrao: string | null }) {
  if (!padrao) return null;
  const cor = COR_PADRAO[padrao] ?? ROXO_RENOVA;
  return (
    <View style={{ width: 30, height: 30, borderRadius: 9, backgroundColor: comAlfa(cor, 0.15), alignItems: 'center', justifyContent: 'center' }}>
      <Texto variante="corpoForte" style={{ color: cor, fontFamily: fontes.extranegrito }}>
        {padrao}
      </Texto>
    </View>
  );
}

/** Uma avaliação na lista: código, aparelho, loja, valor e a situação. */
export function CartaoRenova({ r }: { r: RenovaResumo }) {
  const cores = useCores();
  return (
    <Cartao onPress={() => irPara(`/modulo/renova/${r.id}`)} acessibilidade={`${r.codigo}, ${r.aparelho}`} style={{ padding: 16, gap: 10 }}>
      <View className="flex-row items-start gap-3">
        <SeloPadrao padrao={r.padrao} />
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2}>
            {r.aparelho}
            {r.cor ? ` · ${r.cor}` : ''}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {`${r.codigo} · ${r.loja ?? 'sem loja'} · ${dataBr(r.data_avaliacao)}`}
          </Texto>
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {`${r.vendedor} · IMEI ${r.imei1}`}
          </Texto>
        </View>
        <Texto variante="corpoForte" style={{ color: ROXO_RENOVA }}>
          {reais(r.valor)}
        </Texto>
      </View>
      <View className="flex-row flex-wrap items-center gap-2">
        <Selo texto={r.situacao.rotulo} cor={COR_SITUACAO[r.situacao.codigo] ?? ROXO_RENOVA} />
        {r.pode_aprovar ? <Selo texto="Você aprova" cor={estado.alerta} ponto={false} /> : null}
        {r.alertas > 0 ? <Selo texto={`${r.alertas} alerta(s)`} cor={estado.alerta} ponto={false} /> : null}
        {r.chamado_id ? <Selo texto={`Chamado #${r.chamado_id}`} cor={cores.texto2} ponto={false} /> : null}
        {!r.numero_venda && r.situacao.codigo !== 'REPROVADA' ? <Selo texto="Sem nº da venda" cor={estado.perigo} ponto={false} /> : null}
      </View>
    </Cartao>
  );
}

/** As três respostas de um item (OK / com observação / não) como botões lado a lado. */
export function EscolhaItem({ opcoes, valor, aoMudar }: { opcoes: Opcao[]; valor: string; aoMudar: (v: string) => void }) {
  const cores = useCores();
  return (
    <View className="flex-row gap-2">
      {opcoes.map((o) => {
        const ativo = valor === o.valor;
        const cor = corDaResposta(o.valor);
        return (
          <Pressionavel
            key={o.valor}
            onPress={() => aoMudar(o.valor)}
            vibrar
            accessibilityRole="radio"
            accessibilityState={{ selected: ativo }}
            accessibilityLabel={o.rotulo}
            style={{
              flex: 1,
              minHeight: 40,
              paddingHorizontal: 6,
              borderRadius: raios.md,
              borderWidth: 1.5,
              borderColor: ativo ? cor : cores.borda,
              backgroundColor: ativo ? comAlfa(cor, 0.14) : cores.superficie,
              alignItems: 'center',
              justifyContent: 'center',
            }}>
            <Texto variante="legenda" style={{ color: ativo ? cor : cores.texto2, fontFamily: ativo ? fontes.negrito : fontes.seminegrito, textAlign: 'center' }} numberOfLines={2}>
              {o.rotulo}
            </Texto>
          </Pressionavel>
        );
      })}
    </View>
  );
}

/** Sim / Não grande (o aparelho liga? o cliente segue?). */
export function SimNao({ valor, aoMudar, rotuloSim = 'Sim', rotuloNao = 'Não' }: { valor: string; aoMudar: (v: 'SIM' | 'NAO') => void; rotuloSim?: string; rotuloNao?: string }) {
  return (
    <EscolhaItem
      opcoes={[
        { valor: 'SIM', rotulo: rotuloSim },
        { valor: 'NAO', rotulo: rotuloNao },
      ]}
      valor={valor === 'SIM' ? 'OK' : valor === 'NAO' ? 'NAO' : ''}
      aoMudar={(v) => aoMudar(v === 'NAO' ? 'NAO' : 'SIM')}
    />
  );
}

/** Caixa de marcar (itens obrigatórios). */
export function Marcar({ marcado, titulo, texto, aoMudar }: { marcado: boolean; titulo: string; texto?: string; aoMudar: (v: boolean) => void }) {
  const cores = useCores();
  return (
    <Pressionavel onPress={() => aoMudar(!marcado)} vibrar accessibilityRole="checkbox" accessibilityState={{ checked: marcado }} accessibilityLabel={titulo} style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start', paddingVertical: 8 }}>
      <View
        style={{
          width: 24,
          height: 24,
          borderRadius: 7,
          borderWidth: 2,
          borderColor: marcado ? estado.sucesso : cores.borda,
          backgroundColor: marcado ? estado.sucesso : 'transparent',
          alignItems: 'center',
          justifyContent: 'center',
          marginTop: 1,
        }}>
        {marcado ? <Icone nome="checkmark" tamanho={16} cor="#FFFFFF" /> : null}
      </View>
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte">{titulo}</Texto>
        {texto ? (
          <Texto variante="legenda" tom="suave">
            {texto}
          </Texto>
        ) : null}
      </View>
    </Pressionavel>
  );
}

/** Aviso colorido em bloco (erro de etapa, alerta do passo a passo). */
export function Aviso({ texto, cor = estado.perigo, icone = 'alert-circle-outline' }: { texto: string; cor?: string; icone?: 'alert-circle-outline' | 'information-circle-outline' | 'warning-outline' | 'checkmark-circle-outline' }) {
  return (
    <View style={{ flexDirection: 'row', gap: 10, padding: 12, borderRadius: raios.md, backgroundColor: comAlfa(cor, 0.1), borderWidth: 1, borderColor: comAlfa(cor, 0.35) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" style={{ color: cor, flex: 1 }}>
        {texto}
      </Texto>
    </View>
  );
}
