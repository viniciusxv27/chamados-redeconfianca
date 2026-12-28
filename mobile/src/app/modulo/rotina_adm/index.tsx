import { router } from 'expo-router';
import { useState } from 'react';
import { Linking, View } from 'react-native';

import { Indicador, TelaModulo } from '@/components/modulos/comum';
import { BlocoRenova, CartaoCategoria, useComecarContagem } from '@/components/modulos/rotina_adm/central';
import { Atalho, COR_TEAL, Faixa, ir, SeletorLoja, TituloSecao } from '@/components/modulos/rotina_adm/pecas';
import { BotaoIcone, Cartao, Entrada, EstadoVazio, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useCentral } from '@/hooks/modulos/rotina_adm';
import { useCores } from '@/providers/tema';
import { abrirNoPortal } from '@/utils/links';

/** Central da loja (Visão Guardião): o /rotina-adm/ da web. */
export default function RotinaAdm() {
  const cores = useCores();
  const [loja, setLoja] = useState<number | null>(null);
  const { data: d, isPending, isError, error, refetch, isRefetching } = useCentral(loja);
  const lojaId = d?.loja?.id ?? null;
  const { comecar, iniciando, categoriaIniciando } = useComecarContagem(lojaId);
  const q = d?.lojas.length && lojaId ? { loja: lojaId } : {};
  const rec = d?.recuperacao;

  return (
    <TelaModulo
      esqueleto="painel"
      titulo="Rotina ADM"
      subtitulo={d ? `${d.hoje_extenso}${d.loja ? ` · ${d.loja.nome}` : ''}` : undefined}
      carregando={isPending}
      erro={isError ? error : undefined}
      aoAtualizar={() => void refetch()}
      atualizando={isRefetching}
      direita={<BotaoIcone icone="open-outline" rotulo="Abrir a Rotina ADM no portal" onPress={() => void abrirNoPortal(`/rotina-adm/${lojaId && d?.lojas.length ? `?loja=${lojaId}` : ''}`, 'Rotina ADM')} />}>
      {d ? (
        <>
          <SeletorLoja lojas={d.lojas} valor={lojaId} aoEscolher={setLoja} />

          {d.minha_contagem ? (
            <Entrada indice={0}>
              <Faixa
                icone="barcode-outline"
                cor={estado.alerta}
                texto={`Você tem uma contagem em andamento (${d.minha_contagem.categoria} · ${d.minha_contagem.loja}). Ela só sai finalizando: toque para continuar.`}
                onPress={() => ir('/modulo/rotina_adm/contagem/[id]', { id: d.minha_contagem?.id })}
              />
            </Entrada>
          ) : null}

          {!d.loja ? (
            <EstadoVazio
              icone="storefront-outline"
              titulo="Sem loja"
              texto={`Seu setor principal não é uma loja. Peça ao SUPERADMIN para ajustar seu cadastro${d.gestor ? '' : ' ou liberar você como Gestor'}.`}
            />
          ) : (
            <>
              <Entrada indice={1}>
                <View className="flex-row flex-wrap gap-3">
                  <Indicador icone="megaphone-outline" rotulo="Chamados em aberto da loja" valor={String(d.chamados_total ?? 0)} cor={estado.perigo} />
                  <Indicador
                    icone="document-text-outline"
                    rotulo="Pendências fiscais (Sem NF)"
                    valor={d.fiscal?.disponivel ? String(d.fiscal.total) : '—'}
                    detalhe={!d.fiscal?.disponivel ? 'Visão SAP indisponível agora' : !d.fiscal.tem_pdv ? 'loja sem linhas na Visão SAP' : `${d.fiscal.mes} neste mês`}
                    cor={estado.alerta}
                  />
                  <Indicador
                    icone="checkbox-outline"
                    rotulo="Check-list de hoje"
                    valor={`${d.checklist_feitos ?? 0}/${d.checklist?.length ?? 0}`}
                    detalhe={`${d.checklist_pct ?? 0}% feito`}
                    cor={estado.sucesso}
                  />
                  <Indicador
                    icone="sync-outline"
                    rotulo="Divergências LVUT em aberto"
                    valor={String(rec?.aberto ?? 0)}
                    detalhe={rec?.protocolo ? `Protocolo ${rec.protocolo.pontos_txt}/${rec.protocolo.maximo}` : undefined}
                    cor={COR_TEAL}
                  />
                </View>
              </Entrada>

              <View className="gap-3">
                <TituloSecao titulo="Atalhos" />
                <Atalho icone="shield-checkmark-outline" titulo="Missão Guardião" detalhe="9 missões, 100 pontos no ciclo" onPress={() => ir('/modulo/rotina_adm/guardiao', d.gestor ? {} : q)} />
                <Atalho
                  icone="megaphone-outline"
                  titulo="Chamados da loja"
                  detalhe={d.chamados_total ? `${d.chamados_total} em aberto` : 'Nenhum em aberto'}
                  cor={estado.perigo}
                  onPress={() => ir('/modulo/rotina_adm/chamados', q)}
                />
                <Atalho
                  icone="checkbox-outline"
                  titulo="Check-list diário da loja"
                  detalhe={d.checklist?.length ? `${d.checklist_feitos} de ${d.checklist.length} feitos hoje` : 'Nenhum item montado para a loja'}
                  cor={estado.sucesso}
                  onPress={() => ir('/modulo/rotina_adm/checklist', q)}
                />
                <Atalho icone="calendar-outline" titulo="Agenda semanal" detalhe="Sua Rotina ADM da semana" cor={estado.info} onPress={() => ir('/modulo/rotina_adm/agenda')} />
                <Atalho
                  icone="sync-outline"
                  titulo="Centro de Recuperação LVUT"
                  detalhe={rec?.aberto ? `${rec.faltando} faltando · ${rec.sobrando} sobrando` : 'Nenhuma divergência em aberto'}
                  cor={COR_TEAL}
                  contador={rec?.aberto || undefined}
                  onPress={() => ir('/modulo/rotina_adm/recuperacao', q)}
                />
                {d.fiscal?.url_web ? (
                  <Atalho icone="document-text-outline" titulo="Ver na Visão SAP" detalhe="Vendas sem NF em aberto" cor={estado.alerta} onPress={() => void abrirNoPortal(d.fiscal?.url_web as string, 'Visão SAP')} />
                ) : null}
                {d.gestor ? <Atalho icone="list-outline" titulo="Montar check-list" detalhe="Itens da loja ou copiar de outra" onPress={() => ir('/modulo/rotina_adm/checklist-editar', { loja: lojaId })} /> : null}
                {d.superadmin ? <Atalho icone="key-outline" titulo="Acessos" detalhe="Quem vê a Rotina ADM e o grupo dos ADMs" cor="#6B7280" onPress={() => ir('/modulo/rotina_adm/acessos')} /> : null}
              </View>

              <View className="gap-3">
                <TituloSecao titulo="Contagem de estoque LVUT" />
                <Texto variante="legenda" tom="suave">
                  Conte cada categoria uma vez por semana bipando os itens que o SAP tem no LVUT da loja.
                </Texto>
                {(d.estoque ?? []).map((c) => (
                  <CartaoCategoria
                    key={c.chave}
                    c={c}
                    podeMarcar={d.pode_marcar}
                    iniciando={iniciando && categoriaIniciando === c.chave}
                    aoComecar={() => comecar(c.chave, c.nome, d.loja?.nome)}
                  />
                ))}
              </View>

              <View className="gap-3">
                <TituloSecao titulo="Renova da loja" />
                <BlocoRenova d={d} />
              </View>

              <View className="gap-3">
                <TituloSecao titulo="Ajuda" />
                {d.link_grupo_adm ? (
                  <Atalho
                    icone="logo-whatsapp"
                    titulo="Grupo dos ADMs no WhatsApp"
                    detalhe="Ficou com dúvida? Peça um help aos outros Guardiões"
                    cor="#25D366"
                    onPress={() => void Linking.openURL(d.link_grupo_adm).catch(() => undefined)}
                  />
                ) : d.superadmin ? (
                  <Atalho icone="logo-whatsapp" titulo="Grupo dos ADMs no WhatsApp" detalhe="Cole o link do grupo para aparecer aqui para todos" cor="#25D366" onPress={() => ir('/modulo/rotina_adm/acessos')} />
                ) : (
                  <Cartao style={{ padding: 14 }}>
                    <Texto variante="legenda" tom="fraco">
                      O link do grupo dos ADMs no WhatsApp ainda não foi configurado.
                    </Texto>
                  </Cartao>
                )}
                <Atalho icone="headset-outline" titulo="Visão suporte / transferência" detalhe="Abrir um chamado para o suporte da loja" cor={estado.info} onPress={() => router.push('/chamado/novo')} />
              </View>
            </>
          )}
          <Texto variante="legenda" className="text-center" style={{ color: cores.texto3 }}>
            {d.papel_nome ? `Seu acesso: ${d.papel_nome}` : ''}
          </Texto>
        </>
      ) : null}
    </TelaModulo>
  );
}
