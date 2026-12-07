/**
 * Peças do Plano de Carreira: o topo (XP e o anel do quanto falta), cada etapa da trilha até Pleno,
 * a situação do pedido e o cartão de decisão do SUPERADMIN. O mesmo desenho de templates/carreira/jornada.html.
 */
import { LinearGradient } from 'expo-linear-gradient';
import { useState } from 'react';
import { Alert, Pressable, View } from 'react-native';

import { Botao, Campo, Cartao, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { Jornada, PedidoPromocao, Requisito, Situacao } from '@/services/modulos/progresso';
import { comAlfa, dataHora } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

/** Os ícones Font Awesome da web, em Ionicons. */
export const ICONE_REQUISITO: Record<string, NomeIcone> = {
  tempo: 'hourglass-outline',
  resultado: 'trending-up-outline',
  satisfacao: 'happy-outline',
  qualidade: 'clipboard-outline',
  assiduidade: 'calendar-outline',
  conduta: 'shield-checkmark-outline',
  formacao: 'school-outline',
  loja: 'storefront-outline',
};

export const COR_SITUACAO: Record<Situacao, string> = { ok: estado.sucesso, falta: estado.alerta, aguardando: '#94A3B8' };
export const ROTULO_SITUACAO: Record<Situacao, string> = { ok: 'Conquistado', falta: 'Em andamento', aguardando: 'Aguardando dado' };

export function Barra({ pct, cor, fundo }: { pct: number; cor: string; fundo?: string }) {
  const cores = useCores();
  return (
    <View style={{ height: 8, borderRadius: 4, backgroundColor: fundo ?? cores.superficie3, overflow: 'hidden' }}>
      <View style={{ width: `${Math.max(0, Math.min(100, pct))}%`, height: 8, borderRadius: 4, backgroundColor: cor }} />
    </View>
  );
}

function frase(j: Jornada, euMesmo: boolean) {
  if (j.pleno) return euMesmo ? 'Você chegou lá: Consultor Pleno.' : 'Consultor Pleno.';
  if (j.concluiu) return euMesmo ? 'Todos os requisitos cumpridos! Seu pedido de promoção está com o SUPERADMIN.' : 'Todos os requisitos cumpridos.';
  if (j.cumpridos === 0) return euMesmo ? 'Seu caminho até Pleno começa aqui. Veja abaixo o que falta em cada etapa.' : 'Nenhum requisito cumprido ainda.';
  return `${euMesmo ? 'Você já conquistou' : 'Conquistou'} ${j.cumpridos} de ${j.total} requisitos. ${j.faltam === 1 ? 'Falta 1' : `Faltam ${j.faltam}`} — veja abaixo o que fazer em cada um.`;
}

/** O topo roxo da jornada: nome, Jr → Pleno, XP e o percentual. */
export function TopoJornada({ jornada, euMesmo }: { jornada: Jornada; euMesmo: boolean }) {
  const p = jornada.pessoa;
  const cores: [string, string, string] = jornada.pleno ? ['#B45309', '#D97706', '#F59E0B'] : ['#4F46E5', '#7C3AED', '#DB2777'];
  return (
    <LinearGradient colors={cores} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ borderRadius: 24, padding: 20, gap: 14 }}>
      <View className="flex-row items-center gap-3">
        <View style={{ width: 52, height: 52, borderRadius: 16, backgroundColor: 'rgba(255,255,255,0.18)', alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: 'rgba(255,255,255,0.35)' }}>
          <Texto variante="titulo2" tom="branco">
            {(p.nome ?? '?')
              .split(' ')
              .filter(Boolean)
              .slice(0, 2)
              .map((x) => x[0]?.toUpperCase())
              .join('')}
          </Texto>
        </View>
        <View className="flex-1">
          <Texto variante="rotulo" tom="branco" style={{ opacity: 0.8 }}>
            Plano de Carreira
          </Texto>
          <Texto variante="titulo3" tom="branco" numberOfLines={1}>
            {euMesmo ? `Olá, ${p.primeiro_nome ?? ''}!` : (p.nome ?? '')}
          </Texto>
          <Texto variante="legenda" tom="branco" style={{ opacity: 0.85 }} numberOfLines={1}>
            {[p.setor, p.cargo].filter(Boolean).join(' · ')}
          </Texto>
        </View>
        <View style={{ alignItems: 'center' }}>
          <Texto variante="titulo1" tom="branco">
            {jornada.percentual}%
          </Texto>
          <Texto variante="legenda" tom="branco" style={{ opacity: 0.85 }}>
            {jornada.cumpridos} de {jornada.total}
          </Texto>
        </View>
      </View>
      <View className="flex-row items-center gap-2">
        <Selo texto="Consultor Jr" cor="#FFFFFF" ponto={false} />
        <Icone nome="arrow-forward" tamanho={14} cor="#FFFFFF" />
        <Selo texto="Consultor Pleno" cor={jornada.pleno ? '#FDE68A' : '#FFFFFF'} ponto={false} />
      </View>
      <View className="gap-1.5">
        <View className="flex-row justify-between">
          <Texto variante="legenda" tom="branco">
            XP da jornada
          </Texto>
          <Texto variante="legenda" tom="branco">
            {jornada.xp} / {jornada.xp_total}
          </Texto>
        </View>
        <Barra pct={(jornada.xp / Math.max(1, jornada.xp_total)) * 100} cor="#FFFFFF" fundo="rgba(255,255,255,0.25)" />
      </View>
      <Texto variante="corpo" tom="branco">
        {frase(jornada, euMesmo)}
      </Texto>
      {jornada.resumo?.mais_perto && !jornada.concluiu ? (
        <Texto variante="legenda" tom="branco">
          {`Mais perto de sair: ${jornada.resumo.mais_perto.titulo} (${jornada.resumo.mais_perto.progresso_pct}%)`}
        </Texto>
      ) : null}
    </LinearGradient>
  );
}

/** Pleno aprovado, pedido em análise ou "ainda não" com o parecer. */
export function SituacaoPedido({ jornada, euMesmo }: { jornada: Jornada; euMesmo: boolean }) {
  const pedido = jornada.pedido;
  const certificado = jornada.certificado ? (
    <Botao titulo={jornada.pleno ? 'Ver certificado' : 'Certificado da jornada'} variante="secundario" icone="ribbon-outline" onPress={() => void abrirNoPortal(jornada.certificado ?? '', 'Certificado')} />
  ) : null;
  if (jornada.pleno) {
    return (
      <Cartao style={{ padding: 16, gap: 10, borderColor: '#F59E0B', borderWidth: 1 }}>
        <View className="flex-row items-center gap-2">
          <Icone nome="trophy-outline" tamanho={20} cor="#D97706" />
          <Texto variante="corpoForte" className="flex-1">
            Promoção a Pleno aprovada{jornada.promovido_em ? ` em ${dataHora(jornada.promovido_em).split(' ')[0]}` : ''}!
          </Texto>
        </View>
        <Texto variante="legenda" tom="suave">
          {euMesmo ? 'Parabéns pela dedicação. Guarde seu certificado.' : 'Já é Consultor Pleno.'}
        </Texto>
        {certificado}
      </Cartao>
    );
  }
  if (pedido?.situacao === 'ANALISE') {
    return (
      <Cartao style={{ padding: 16, gap: 10 }}>
        <View className="flex-row items-center gap-2">
          <Icone nome="paper-plane-outline" tamanho={20} cor={estado.info} />
          <Texto variante="corpoForte" className="flex-1">
            Enviado para análise do SUPERADMIN
          </Texto>
        </View>
        <Texto variante="legenda" tom="suave">
          Desde {dataHora(pedido.criado_em)}.{euMesmo ? ' Você recebe um aviso assim que houver decisão.' : ''}
        </Texto>
        {jornada.concluiu ? certificado : null}
      </Cartao>
    );
  }
  if (pedido?.situacao === 'NAO_AGORA') {
    return (
      <Cartao style={{ padding: 16, gap: 8 }}>
        <Texto variante="corpoForte">Retorno do pedido de {dataHora(pedido.criado_em).split(' ')[0]}: ainda não</Texto>
        {pedido.parecer ? (
          <Texto variante="corpo" tom="suave">
            “{pedido.parecer}”
          </Texto>
        ) : null}
        <Texto variante="legenda" tom="fraco">
          Continue cumprindo os requisitos: um novo pedido sai sozinho no próximo trimestre.
        </Texto>
      </Cartao>
    );
  }
  return certificado;
}

/** Uma etapa da trilha. */
export function CartaoRequisito({ r }: { r: Requisito }) {
  const cores = useCores();
  const [aberto, setAberto] = useState(false);
  const cor = r.cor ?? COR_SITUACAO[r.situacao];
  return (
    <Cartao style={{ padding: 16, gap: 10, opacity: r.situacao === 'aguardando' ? 0.85 : 1 }}>
      <View className="flex-row items-center gap-3">
        <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: r.situacao === 'aguardando' ? cores.superficie3 : cor, alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={ICONE_REQUISITO[r.chave] ?? 'flag-outline'} tamanho={20} cor={r.situacao === 'aguardando' ? cores.texto3 : '#FFFFFF'} />
          {r.situacao === 'ok' ? (
            <View style={{ position: 'absolute', right: -5, bottom: -5, width: 20, height: 20, borderRadius: 10, backgroundColor: estado.sucesso, alignItems: 'center', justifyContent: 'center', borderWidth: 2, borderColor: cores.superficie }}>
              <Icone nome="checkmark" tamanho={11} cor="#FFFFFF" />
            </View>
          ) : null}
        </View>
        <View className="flex-1">
          <Texto variante="rotulo" tom="fraco">
            Etapa {r.numero}
          </Texto>
          <Texto variante="corpoForte">{r.titulo}</Texto>
        </View>
        <Selo texto={ROTULO_SITUACAO[r.situacao]} cor={COR_SITUACAO[r.situacao]} />
      </View>
      <Texto variante="corpo">{r.valor}</Texto>
      <Barra pct={r.progresso_pct} cor={r.situacao === 'ok' ? estado.sucesso : cor} />
      {r.dica ? (
        <Texto variante="legenda" tom="suave">
          {r.dica}
        </Texto>
      ) : null}
      {r.pilares.length ? (
        <View className="flex-row flex-wrap gap-1.5">
          {r.pilares.map((p) => (
            <Selo key={p.nome} texto={`${p.nome} ${p.media == null ? '—' : Math.round(p.media)}%`} cor={p.ok ? estado.sucesso : estado.alerta} ponto={false} />
          ))}
        </View>
      ) : null}
      {r.trilhas.length ? (
        <View className="gap-1">
          {r.trilhas.map((t) => (
            <View key={t.id} className="flex-row items-center gap-2">
              <Icone nome={t.feita ? 'checkmark-circle' : 'ellipse-outline'} tamanho={16} cor={t.feita ? estado.sucesso : cores.texto3} />
              <Texto variante="legenda" className="flex-1">
                {t.nome}
              </Texto>
            </View>
          ))}
        </View>
      ) : null}
      <Pressable onPress={() => setAberto(!aberto)} accessibilityRole="button" accessibilityLabel="Como é medido" hitSlop={8}>
        <View className="flex-row items-center gap-1">
          <Icone nome={aberto ? 'chevron-down' : 'chevron-forward'} tamanho={14} cor={cores.texto3} />
          <Texto variante="legenda" tom="fraco">
            Como é medido
          </Texto>
        </View>
      </Pressable>
      {aberto ? (
        <Texto variante="legenda" tom="suave">
          {r.como} · {r.onde}
        </Texto>
      ) : null}
    </Cartao>
  );
}

/** A trilha inteira: topo, situação do pedido e as etapas até o Pleno. */
export function TrilhaJornada({ jornada, euMesmo }: { jornada: Jornada; euMesmo: boolean }) {
  return (
    <>
      <TopoJornada jornada={jornada} euMesmo={euMesmo} />
      <SituacaoPedido jornada={jornada} euMesmo={euMesmo} />
      <View className="gap-1">
        <Texto variante="titulo3">O caminho até Pleno</Texto>
        <Texto variante="legenda" tom="fraco">
          {jornada.total} requisitos. Cada um conquistado acende na trilha.
        </Texto>
      </View>
      {jornada.requisitos.map((r) => (
        <CartaoRequisito key={r.chave} r={r} />
      ))}
      <Cartao style={{ padding: 16, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <View style={{ width: 44, height: 44, borderRadius: 14, backgroundColor: comAlfa('#D97706', jornada.pleno ? 1 : 0.15), alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome="trophy-outline" tamanho={20} cor={jornada.pleno ? '#FFFFFF' : '#D97706'} />
        </View>
        <View className="flex-1">
          <Texto variante="corpoForte">Consultor Pleno</Texto>
          <Texto variante="legenda" tom="suave">
            {jornada.pleno ? 'Conquistado!' : jornada.concluiu ? 'Pedido enviado para o SUPERADMIN.' : `Cumprindo os ${jornada.total}, o pedido vai sozinho para análise.`}
          </Texto>
        </View>
      </Cartao>
    </>
  );
}

/** Pedido em análise: parecer + Promover / Ainda não (views.decidir). */
export function DecidirPedido({ pedido, nome, ocupado, aoDecidir }: { pedido: PedidoPromocao; nome: string; ocupado: boolean; aoDecidir: (decisao: 'PROMOVIDO' | 'NAO_AGORA', parecer: string) => void }) {
  const [parecer, setParecer] = useState('');
  return (
    <View className="gap-2.5">
      {pedido.requisitos.length ? (
        <View className="gap-1">
          {pedido.requisitos.map((r) => (
            <View key={r.chave} className="flex-row items-start gap-2">
              <Icone nome={r.situacao === 'ok' ? 'checkmark-circle' : 'ellipse-outline'} tamanho={15} cor={COR_SITUACAO[r.situacao as Situacao] ?? '#94A3B8'} />
              <Texto variante="legenda" tom="suave" className="flex-1">
                {r.titulo}: {r.valor}
              </Texto>
            </View>
          ))}
        </View>
      ) : null}
      <Campo placeholder="Parecer (obrigatório para “ainda não”)" value={parecer} onChangeText={setParecer} multiline />
      <View className="flex-row gap-2">
        <Botao
          titulo="Promover"
          icone="trophy-outline"
          larguraTotal={false}
          style={{ flex: 1 }}
          carregando={ocupado}
          onPress={() =>
            Alert.alert('Promover a Consultor Pleno?', nome, [
              { text: 'Cancelar', style: 'cancel' },
              { text: 'Promover', onPress: () => aoDecidir('PROMOVIDO', parecer) },
            ])
          }
        />
        <Botao titulo="Ainda não" variante="secundario" larguraTotal={false} style={{ flex: 1 }} desativado={ocupado} onPress={() => aoDecidir('NAO_AGORA', parecer)} />
      </View>
    </View>
  );
}
