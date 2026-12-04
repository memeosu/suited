import { Composition } from "remotion";
import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { Engine, Intro, Outro, Product } from "./scenes";

// 105 + 420 + 210 + 135 frames, less three 15-frame crossfades: 825 frames, 27.5s
export const PokerOddsLabFilm: React.FC = () => {
  return (
    <TransitionSeries>
      <TransitionSeries.Sequence name="Title" durationInFrames={105}>
        <Intro />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={linearTiming({ durationInFrames: 15 })} />
      <TransitionSeries.Sequence name="Product" durationInFrames={420}>
        <Product />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={linearTiming({ durationInFrames: 15 })} />
      <TransitionSeries.Sequence name="Engine" durationInFrames={210}>
        <Engine />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={linearTiming({ durationInFrames: 15 })} />
      <TransitionSeries.Sequence name="Close" durationInFrames={135}>
        <Outro />
      </TransitionSeries.Sequence>
    </TransitionSeries>
  );
};

export const MyComposition = () => {
  return (
    <Composition
      id="PokerOddsLab"
      component={PokerOddsLabFilm}
      durationInFrames={825}
      fps={30}
      width={1920}
      height={1080}
    />
  );
};
