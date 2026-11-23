import java.io.BufferedReader;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import weka.classifiers.AbstractClassifier;
import weka.core.Instance;
import weka.core.Instances;
import weka.core.Utils;
import weka.core.Version;

/** Fit the recorded Weka classifier on each official OpenML task 3 split. */
class OpenmlWeka {
    private static Instances read(String file) throws Exception {
        try (BufferedReader reader = Files.newBufferedReader(Path.of(file))) {
            return new Instances(reader);
        }
    }

    private static int index(double value) {
        if (value < 0 || value != (int) value) {
            throw new IllegalArgumentException("Expected a non-negative integer in the official split");
        }
        return (int) value;
    }

    public static void main(String[] args) throws Exception {
        Instances data = read(args[0]);
        Instances split = read(args[1]);
        String classifier = args[2];
        String[] options = Arrays.copyOfRange(args, 3, args.length);
        data.setClass(data.attribute("class"));
        int won = data.classAttribute().indexOfValue("won");
        int nowin = data.classAttribute().indexOfValue("nowin");
        boolean[] heldOut = new boolean[data.numInstances()];
        if (data.numClasses() != 2 || won < 0 || nowin < 0 || split.numInstances() != data.numInstances() * 10) {
            throw new IllegalArgumentException("Expected the original binary chess task with ten folds");
        }
        System.out.println("fold,row_id,truth,prediction,confidence_won,confidence_nowin");
        for (int fold = 0; fold < 10; fold++) {
            Instances train = new Instances(data, 0);
            List<Integer> test = new ArrayList<>();
            boolean[] seen = new boolean[data.numInstances()];
            for (Instance part : split) {
                if (index(part.value(split.attribute("repeat"))) != 0) {
                    throw new IllegalArgumentException("Unexpected repeat in the archived protocol");
                }
                if (index(part.value(split.attribute("fold"))) != fold) {
                    continue;
                }
                int row = index(part.value(split.attribute("rowid")));
                if (seen[row]) {
                    throw new IllegalArgumentException("Repeated case in train or test");
                }
                seen[row] = true;
                switch (part.stringValue(split.attribute("type"))) {
                    case "TRAIN" -> train.add(data.instance(row));
                    case "TEST" -> test.add(row);
                    default -> throw new IllegalArgumentException("Unexpected split type");
                }
            }
            if (train.numInstances() + test.size() != data.numInstances() || test.isEmpty()) {
                throw new IllegalArgumentException("Each original fold must partition the task rows");
            }
            AbstractClassifier model = (AbstractClassifier) AbstractClassifier.forName(classifier, options.clone());
            if (fold == 0) {
                System.err.printf("weka=%s classifier=%s revision=%s%n", Version.VERSION, classifier, model.getRevision());
            }
            model.buildClassifier(train);
            for (int row : test) {
                if (heldOut[row]) {
                    throw new IllegalArgumentException("Repeated case across held-out folds");
                }
                heldOut[row] = true;
                Instance instance = data.instance(row);
                String truth = instance.stringValue(data.classIndex());
                Instance blinded = (Instance) instance.copy();
                blinded.setClassMissing();
                double[] distribution = model.distributionForInstance(blinded);
                String predicted = data.classAttribute().value(Utils.maxIndex(distribution));
                System.out.printf("%d,%d,%s,%s,%s,%s%n", fold, row, truth, predicted,
                                  distribution[won], distribution[nowin]);
            }
        }
        for (boolean seen : heldOut) {
            if (!seen) {
                throw new IllegalArgumentException("A chess row received no held-out prediction");
            }
        }
    }
}
